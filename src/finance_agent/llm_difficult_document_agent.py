from __future__ import annotations

import base64
import json
import mimetypes
import os
from dataclasses import dataclass
from pathlib import Path
from urllib import error, request

from pypdf import PdfReader

from .extraction_agent import ExtractionResult, payload_to_record, record_to_payload

DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"


@dataclass(slots=True)
class DifficultDocumentAgent:
    cache_dir: Path
    api_key: str | None = None
    base_url: str | None = None
    model: str | None = None
    timeout_seconds: int = 45

    def __post_init__(self) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        env_values = load_dotenv_values(find_dotenv_path())
        openai_api_key = first_non_empty(os.getenv("OPENAI_API_KEY"), env_values.get("OPENAI_API_KEY"))
        azure_api_key = first_non_empty(os.getenv("AZURE_OPENAI_API_KEY"), env_values.get("AZURE_OPENAI_API_KEY"))
        foundry_api_key = first_non_empty(os.getenv("FOUNDRY_API_KEY"), env_values.get("FOUNDRY_API_KEY"))
        if self.api_key is None:
            self.api_key = first_non_empty(
                openai_api_key,
                azure_api_key,
                foundry_api_key,
            )
        if self.base_url is None:
            self.base_url = normalize_base_url(
                first_non_empty(
                    os.getenv("OPENAI_BASE_URL"),
                    env_values.get("OPENAI_BASE_URL"),
                    os.getenv("AZURE_OPENAI_BASE_URL"),
                    env_values.get("AZURE_OPENAI_BASE_URL"),
                    os.getenv("FOUNDRY_BASE_URL"),
                    env_values.get("FOUNDRY_BASE_URL"),
                )
                or DEFAULT_OPENAI_BASE_URL
            )
        if self.model is None:
            if openai_api_key:
                self.model = first_non_empty(os.getenv("OPENAI_MODEL"), env_values.get("OPENAI_MODEL"))
            elif azure_api_key:
                self.model = first_non_empty(os.getenv("AZURE_OPENAI_MODEL"), env_values.get("AZURE_OPENAI_MODEL"))
            elif foundry_api_key:
                self.model = first_non_empty(os.getenv("FOUNDRY_MODEL"), env_values.get("FOUNDRY_MODEL"))
            else:
                self.model = first_non_empty(os.getenv("OPENAI_MODEL"), env_values.get("OPENAI_MODEL"))

            if not self.model:
                self.model = "gpt-5.4-mini"

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    def refine(self, path: Path, current: ExtractionResult) -> ExtractionResult | None:
        if not self.enabled:
            return None

        cache_path = self.cache_dir / f"{current.source_hash}.json"
        if cache_path.exists():
            payload = json.loads(cache_path.read_text(encoding="utf-8"))
            return self._result_from_payload(payload, current)

        document_text = extract_document_text(path)
        image_data_url = build_image_data_url(path)
        attachment_context = load_attachment_context(path)
        if not document_text and not image_data_url:
            return None

        payload = self._call_openai(document_text, image_data_url, attachment_context, current)
        if payload is None:
            return None

        cache_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return self._result_from_payload(payload, current)

    def _call_openai(
        self,
        document_text: str,
        image_data_url: str | None,
        attachment_context: dict,
        current: ExtractionResult,
    ) -> dict | None:
        schema = {
            "name": "invoice_refinement",
            "strict": True,
            "schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "confidence": {"type": "number"},
                    "issues": {"type": "array", "items": {"type": "string"}},
                    "records": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                "vendor": {"type": "string"},
                                "invoice_date": {"type": "string"},
                                "total_amount": {"type": "number"},
                                "currency": {"type": "string"},
                                "items": {
                                    "type": "array",
                                    "items": {
                                        "type": "object",
                                        "additionalProperties": False,
                                        "properties": {
                                            "description": {"type": "string"},
                                            "amount": {"type": "number"},
                                            "category_hint": {"type": ["string", "null"]},
                                        },
                                        "required": ["description", "amount", "category_hint"],
                                    },
                                },
                            },
                            "required": ["vendor", "invoice_date", "total_amount", "currency", "items"],
                        },
                    },
                },
                "required": ["confidence", "issues", "records"],
            },
        }

        context_summary = build_attachment_context_summary(attachment_context)
        prompt = (
            "Refine the local invoice extraction.\n"
            "Return only the final structured extraction.\n"
            "Prefer merchants that are actually shown in the document text.\n"
            "For receipts, prefer the printed total over the noisy OCR item sum.\n"
            "If the input is a mobile app screenshot, extract the spending shown on screen.\n"
            "When multiple screenshots came from the same email, use the email context to interpret them as parts of one spending workflow.\n"
            "Use YYYY-MM-DD dates.\n"
            "Keep issues short.\n\n"
            f"Document type: {current.document_type}\n"
            f"Local confidence: {current.confidence:.2f}\n"
            f"Local issues: {', '.join(current.issues) or 'none'}\n"
            f"Local records: {json.dumps([record_to_payload(record) for record in current.records], ensure_ascii=True)}\n\n"
            f"Email context:\n{context_summary}\n\n"
            f"Document text:\n{document_text or '[no local text extraction available]'}"
        )

        user_content: str | list[dict[str, object]]
        if image_data_url:
            user_content = [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": image_data_url}},
            ]
        else:
            user_content = prompt

        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": "You repair difficult invoice extraction results and return strict JSON."},
                {"role": "user", "content": user_content},
            ],
            "response_format": {"type": "json_schema", "json_schema": schema},
        }
        req = request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "api-key": self.api_key,
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with request.urlopen(req, timeout=self.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (TimeoutError, error.URLError, error.HTTPError, json.JSONDecodeError):
            return None

        try:
            return json.loads(payload["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError, json.JSONDecodeError):
            return None

    def _result_from_payload(self, payload: dict, current: ExtractionResult) -> ExtractionResult:
        records = []
        current_records = current.records
        for index, record_payload in enumerate(payload.get("records", [])):
            items_payload = record_payload.get("items", [])
            if index < len(current_records) and not items_payload and current_records[index].items:
                items_payload = [
                    {
                        "description": item.description,
                        "amount": item.amount,
                        "category_hint": item.category_hint,
                    }
                    for item in current_records[index].items
                ]
            records.append(
                payload_to_record(
                    {
                        "source_path": current.source_path,
                        "vendor": record_payload["vendor"],
                        "invoice_date": record_payload["invoice_date"],
                        "total_amount": record_payload["total_amount"],
                        "currency": record_payload.get("currency", "EUR") or "EUR",
                        "detected_category": "Other",
                        "items": [
                            {
                                "description": item["description"],
                                "amount": item["amount"],
                                "category_hint": item.get("category_hint"),
                            }
                            for item in items_payload
                        ],
                    }
                )
            )

        return ExtractionResult(
            source_path=current.source_path,
            source_hash=current.source_hash,
            document_type=current.document_type,
            confidence=float(payload.get("confidence", current.confidence)),
            issues=list(payload.get("issues", current.issues)),
            records=records or current.records,
            cache_hit=False,
            used_llm_fallback=True,
        )


def extract_document_text(path: Path, limit: int = 12000) -> str:
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            reader = PdfReader(str(path))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        elif suffix in {".txt", ".json", ".csv"}:
            text = path.read_text(encoding="utf-8", errors="ignore")
        else:
            return ""
    except Exception:
        return ""

    normalized = " ".join(text.split())
    return normalized[:limit]


def build_image_data_url(path: Path) -> str | None:
    if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
        return None
    try:
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    except OSError:
        return None
    mime_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return f"data:{mime_type};base64,{encoded}"


def load_attachment_context(path: Path) -> dict:
    sidecar_path = path.with_name(f"{path.name}.emailmeta")
    if not sidecar_path.exists():
        return {}
    try:
        return json.loads(sidecar_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def build_attachment_context_summary(context: dict) -> str:
    if not context:
        return "No email context available."
    parts = [
        f"From: {context.get('from') or 'unknown'}",
        f"Subject: {context.get('subject') or 'unknown'}",
        f"Date: {context.get('date') or 'unknown'}",
        f"Snippet: {context.get('snippet') or 'none'}",
        f"Supported attachments in email: {context.get('supported_attachment_count', 0)}",
        f"Image attachments in email: {context.get('image_attachment_count', 0)}",
        f"Klarna related: {'yes' if context.get('is_klarna_related') else 'no'}",
    ]
    attachment_names = context.get("supported_attachments") or []
    if attachment_names:
        parts.append(f"Attachment names: {', '.join(str(name) for name in attachment_names)}")
    return "\n".join(parts)


def find_dotenv_path() -> Path:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / ".env"
        if candidate.exists():
            return candidate
    return Path(".env")


def load_dotenv_values(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}

    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values


def first_non_empty(*values: str | None) -> str | None:
    for value in values:
        if value:
            return value
    return None


def normalize_base_url(value: str) -> str:
    base = value.rstrip("/")
    if "/api/projects/" in base:
        prefix = base.split("/api/projects/", 1)[0]
        if prefix.endswith(".services.ai.azure.com") or prefix.endswith(".openai.azure.com"):
            return f"{prefix}/openai/v1"
    if base.endswith("/openai/v1"):
        return base
    if base.endswith("/v1"):
        return base
    if base.endswith(".openai.azure.com") or base.endswith(".services.ai.azure.com"):
        return f"{base}/openai/v1"
    return base
