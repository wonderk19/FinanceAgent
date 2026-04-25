from __future__ import annotations

import base64
import json
import mimetypes
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from .live_dashboard import LIVE_INPUT_DIR, STATE_DIR, UPLOAD_LIBRARY_DIR, ensure_live_dirs
from .pipeline import run_analysis

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
ALLOWED_SUFFIXES = {".pdf", ".txt", ".json", ".csv", ".png", ".jpg", ".jpeg", ".webp"}
DEFAULT_QUERY = (
    "in:anywhere -in:trash -in:spam has:attachment "
    "(invoice OR receipt OR bill OR order OR rechnung OR kassenbon OR einkauf OR edeka OR dm OR klarna OR ae)"
)
PROCESSED_LABEL_NAME = "Imported"


def sync_invoices_from_gmail(
    credentials_path: str = "credentials.json",
    token_path: str = "token.json",
    query: str = DEFAULT_QUERY,
    archive_processed: bool = False,
) -> dict:
    ensure_live_dirs()
    service = build("gmail", "v1", credentials=load_credentials(credentials_path, token_path))
    processed_label_id = get_or_create_label(service, PROCESSED_LABEL_NAME)
    state_path = STATE_DIR / "gmail_sync_state.json"
    state = load_state(state_path)

    response = service.users().messages().list(userId="me", q=query, maxResults=100).execute()
    messages = response.get("messages", [])

    imported_files = []
    imported_message_ids = []
    archived_message_ids = []

    for message_ref in messages:
        message_id = message_ref["id"]
        message = service.users().messages().get(userId="me", id=message_id, format="full").execute()
        attachments = collect_attachments(message)
        message_context = build_message_context(message, attachments)
        has_supported_attachment = any(Path(attachment["filename"]).suffix.lower() in ALLOWED_SUFFIXES for attachment in attachments)

        if archive_processed and has_supported_attachment and message_id not in state.get("archived_message_ids", []):
            service.users().messages().modify(
                userId="me",
                id=message_id,
                body={
                    "removeLabelIds": ["INBOX", "UNREAD"],
                    "addLabelIds": [processed_label_id],
                },
            ).execute()
            archived_message_ids.append(message_id)

        if message_id in state["processed_message_ids"]:
            continue

        saved_any = False

        for attachment in attachments:
            suffix = Path(attachment["filename"]).suffix.lower()
            if suffix not in ALLOWED_SUFFIXES:
                continue

            content = fetch_attachment_bytes(service, message_id, attachment["attachment_id"])
            target_name = uniquify_filename(LIVE_INPUT_DIR / attachment["filename"], message_id)
            target_name.write_bytes(content)
            write_attachment_context(target_name, message_context)
            copy_into_upload_library(target_name)
            imported_files.append(str(target_name))
            saved_any = True

        if saved_any:
            imported_message_ids.append(message_id)

    if imported_message_ids:
        state["processed_message_ids"].extend(imported_message_ids)
        state["processed_message_ids"] = state["processed_message_ids"][-1000:]
    if archived_message_ids:
        state.setdefault("archived_message_ids", []).extend(archived_message_ids)
        state["archived_message_ids"] = state["archived_message_ids"][-1000:]
    if imported_message_ids or archived_message_ids:
        state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")

    live_output_dir = Path("instance") / "live_dashboard"
    records, _analysis = run_analysis([str(LIVE_INPUT_DIR), str(UPLOAD_LIBRARY_DIR)], str(live_output_dir))
    return {
        "messages_seen": len(messages),
        "messages_imported": len(imported_message_ids),
        "messages_archived": len(archived_message_ids),
        "files_imported": len(imported_files),
        "invoice_count": len(records),
        "saved_files": imported_files,
    }


def load_credentials(credentials_path: str, token_path: str) -> Credentials:
    creds = None
    token_file = Path(token_path)
    if token_file.exists():
        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(credentials_path, SCOPES)
            creds = flow.run_local_server(port=0)
        token_file.write_text(creds.to_json(), encoding="utf-8")
    return creds


def load_state(state_path: Path) -> dict:
    if state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state.setdefault("processed_message_ids", [])
        state.setdefault("archived_message_ids", [])
        return state
    return {"processed_message_ids": [], "archived_message_ids": []}


def get_or_create_label(service, label_name: str) -> str:
    labels_response = service.users().labels().list(userId="me").execute()
    for label in labels_response.get("labels", []):
        if label.get("name") == label_name:
            return label["id"]

    created = (
        service.users()
        .labels()
        .create(
            userId="me",
            body={
                "name": label_name,
                "labelListVisibility": "labelShow",
                "messageListVisibility": "show",
            },
        )
        .execute()
    )
    return created["id"]


def collect_attachments(message: dict) -> list[dict]:
    payload = message.get("payload", {})
    parts = payload.get("parts", [])
    attachments = []

    for part in walk_parts(parts):
        filename = part.get("filename") or ""
        body = part.get("body", {})
        attachment_id = body.get("attachmentId")
        if not filename or not attachment_id:
            continue
        attachments.append(
            {
                "filename": sanitize_filename(filename),
                "attachment_id": attachment_id,
                "mime_type": part.get("mimeType") or mimetypes.guess_type(filename)[0] or "application/octet-stream",
            }
        )
    return attachments


def build_message_context(message: dict, attachments: list[dict]) -> dict:
    headers = message.get("payload", {}).get("headers", [])
    supported_attachments = [
        attachment["filename"]
        for attachment in attachments
        if Path(attachment["filename"]).suffix.lower() in ALLOWED_SUFFIXES
    ]
    image_attachments = [
        filename
        for filename in supported_attachments
        if Path(filename).suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
    ]
    joined_context = " ".join(
        filter(
            None,
            [
                read_header(headers, "From"),
                read_header(headers, "Subject"),
                message.get("snippet", ""),
            ],
        )
    ).lower()
    return {
        "message_id": message.get("id"),
        "thread_id": message.get("threadId"),
        "from": read_header(headers, "From"),
        "subject": read_header(headers, "Subject"),
        "date": read_header(headers, "Date"),
        "snippet": message.get("snippet", ""),
        "supported_attachment_count": len(supported_attachments),
        "supported_attachments": supported_attachments,
        "image_attachment_count": len(image_attachments),
        "is_klarna_related": "klarna" in joined_context,
    }


def read_header(headers: list[dict], name: str) -> str:
    for header in headers:
        if header.get("name", "").lower() == name.lower():
            return header.get("value", "")
    return ""


def write_attachment_context(path: Path, context: dict) -> None:
    sidecar_path = path.with_name(f"{path.name}.emailmeta")
    sidecar_path.write_text(json.dumps(context, indent=2), encoding="utf-8")


def walk_parts(parts: list[dict]) -> list[dict]:
    found = []
    for part in parts:
        found.append(part)
        children = part.get("parts") or []
        if children:
            found.extend(walk_parts(children))
    return found


def fetch_attachment_bytes(service, message_id: str, attachment_id: str) -> bytes:
    attachment = (
        service.users()
        .messages()
        .attachments()
        .get(userId="me", messageId=message_id, id=attachment_id)
        .execute()
    )
    return base64.urlsafe_b64decode(attachment["data"].encode("utf-8"))


def sanitize_filename(filename: str) -> str:
    sanitized = "".join(char if char.isalnum() or char in {".", "-", "_"} else "_" for char in filename)
    return sanitized or "attachment.bin"


def uniquify_filename(path: Path, message_id: str) -> Path:
    candidate = path
    if not candidate.exists():
        return candidate
    return candidate.with_name(f"{candidate.stem}_{message_id}{candidate.suffix}")


def copy_into_upload_library(path: Path) -> None:
    import hashlib

    UPLOAD_LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    target = UPLOAD_LIBRARY_DIR / f"{digest}{path.suffix.lower()}"
    if target.exists():
        return
    target.write_bytes(path.read_bytes())
