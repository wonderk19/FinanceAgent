from __future__ import annotations

import argparse

from .gmail_sync import DEFAULT_QUERY, sync_invoices_from_gmail


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Sync invoice attachments from Gmail and refresh the live dashboard.")
    parser.add_argument("--credentials", default="credentials.json", help="Path to Google OAuth client credentials JSON.")
    parser.add_argument("--token", default="token.json", help="Path to stored Gmail token JSON.")
    parser.add_argument("--query", default=DEFAULT_QUERY, help="Gmail search query for invoice emails.")
    parser.add_argument("--archive-processed", action="store_true", help="Archive Gmail messages after successful import.")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    result = sync_invoices_from_gmail(args.credentials, args.token, args.query, args.archive_processed)
    print(f"Messages scanned: {result['messages_seen']}")
    print(f"Messages imported: {result['messages_imported']}")
    print(f"Messages archived: {result['messages_archived']}")
    print(f"Files imported: {result['files_imported']}")
    print(f"Invoices in live dashboard: {result['invoice_count']}")
    print("Note: Live dashboard now merges Gmail + uploaded invoices from data/uploaded_invoices/.")


if __name__ == "__main__":
    main()
