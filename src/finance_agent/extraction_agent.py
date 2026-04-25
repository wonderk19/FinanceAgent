from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

from .models import InvoiceItem, InvoiceRecord
from .parsers import IMAGE_DOCUMENT_SUFFIXES, items_total_difference, parse_document


@dataclass(slots=True)
class ExtractionResult:
    source_path: str
    source_hash: str
    document_type: str
    confidence: float
    issues: list[str]
    records: list[InvoiceRecord]
    cache_hit: bool = False
    used_llm_fallback: bool = False


class DocumentExtractionAgent:
    """Local, cache-first extraction agent.

    This agent is designed to minimize future token usage by:
    - using deterministic code paths first
    - caching structured extraction output by file hash
    - emitting confidence/issues so only hard files need escalation later
    """

    def __init__(self, cache_dir: Path) -> None:
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def extract(self, path: Path) -> ExtractionResult:
        source_hash = sha256_file(path)
        cache_path = self.cache_dir / f"{source_hash}.json"
        if cache_path.exists():
            payload = json.loads(cache_path.read_text(encoding="utf-8"))
            return self._from_payload(payload, cache_hit=True)

        records = parse_document(path)
        document_type = infer_document_type(path, records)
        confidence, issues = score_extraction(path, records, document_type)

        result = ExtractionResult(
            source_path=str(path),
            source_hash=source_hash,
            document_type=document_type,
            confidence=confidence,
            issues=issues,
            records=records,
        )
        cache_path.write_text(json.dumps(self._to_payload(result), indent=2), encoding="utf-8")
        return result

    def _to_payload(self, result: ExtractionResult) -> dict:
        return {
            "source_path": result.source_path,
            "source_hash": result.source_hash,
            "document_type": result.document_type,
            "confidence": result.confidence,
            "issues": result.issues,
            "used_llm_fallback": result.used_llm_fallback,
            "records": [record_to_payload(record) for record in result.records],
        }

    def _from_payload(self, payload: dict, cache_hit: bool) -> ExtractionResult:
        return ExtractionResult(
            source_path=payload["source_path"],
            source_hash=payload["source_hash"],
            document_type=payload["document_type"],
            confidence=float(payload["confidence"]),
            issues=list(payload.get("issues", [])),
            records=[payload_to_record(record_payload) for record_payload in payload.get("records", [])],
            cache_hit=cache_hit,
            used_llm_fallback=bool(payload.get("used_llm_fallback", False)),
        )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def infer_document_type(path: Path, records: list[InvoiceRecord]) -> str:
    name = path.name.lower()
    if path.suffix.lower() in IMAGE_DOCUMENT_SUFFIXES:
        if "klarna" in name:
            return "payment_app_screenshot"
        return "screenshot"
    if "american_express" in name or "americanexpress" in name:
        return "card_statement"
    if "kassenbon" in name or "receipt" in name or "bon" in name:
        return "receipt"
    if "picnic" in name:
        return "delivery_receipt"
    if len(records) > 1:
        return "multi_transaction_document"
    return "invoice"


def score_extraction(path: Path, records: list[InvoiceRecord], document_type: str) -> tuple[float, list[str]]:
    issues: list[str] = []
    confidence = 0.95

    if not records:
        return 0.0, ["no_records_extracted"]

    filename_stub = path.stem.lower()
    if any(record.vendor.lower() == filename_stub for record in records):
        confidence -= 0.15
        issues.append("vendor_fell_back_to_filename")

    if document_type == "card_statement" and any(record.vendor == "American Express" for record in records):
        confidence -= 0.25
        issues.append("statement_not_split_into_transactions")

    if document_type != "card_statement":
        sparse_records = [record for record in records if record.detected_category == "Other" and not record.items]
        if sparse_records:
            confidence -= 0.1
            issues.append("sparse_non_statement_record")

    if any(record.total_amount <= 0 for record in records):
        confidence -= 0.3
        issues.append("non_positive_total_detected")

    if any(items_total_difference(record) > 0.1 for record in records):
        confidence -= 0.15
        issues.append("receipt_total_mismatch_items_sum")

    if len(records) == 1 and records[0].vendor == "Picnic" and len(records[0].items) < 3:
        confidence -= 0.2
        issues.append("picnic_item_extraction_is_sparse")

    return max(confidence, 0.05), issues


def record_to_payload(record: InvoiceRecord) -> dict:
    return {
        "source_path": record.source_path,
        "vendor": record.vendor,
        "invoice_date": record.invoice_date.isoformat(),
        "total_amount": record.total_amount,
        "currency": record.currency,
        "detected_category": record.detected_category,
        "items": [asdict(item) for item in record.items],
    }


def payload_to_record(payload: dict) -> InvoiceRecord:
    return InvoiceRecord(
        source_path=payload["source_path"],
        vendor=payload["vendor"],
        invoice_date=date.fromisoformat(payload["invoice_date"]),
        total_amount=float(payload["total_amount"]),
        currency=payload.get("currency", "EUR"),
        detected_category=payload.get("detected_category", "Other"),
        items=[InvoiceItem(**item_payload) for item_payload in payload.get("items", [])],
    )
