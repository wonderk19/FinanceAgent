from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .classifier import classify_invoice
from .models import InvoiceRecord


@dataclass(slots=True)
class ValidationSummary:
    total_records: int
    deduplicated_records: int
    low_confidence_documents: int
    warnings: list[str]


class DataNormalizationValidationAgent:
    """Normalizes deterministic fields and validates record quality.

    The goal is to keep token use low by doing vendor cleanup, dedupe, and sanity
    checks in code before any future LLM review is considered.
    """

    def __init__(self, review_dir: Path) -> None:
        self.review_dir = review_dir
        self.review_dir.mkdir(parents=True, exist_ok=True)

    def normalize_and_validate(self, extraction_results: list, rules: dict) -> tuple[list[InvoiceRecord], ValidationSummary]:
        normalized: list[InvoiceRecord] = []
        seen: set[tuple[str, str, str, float]] = set()
        warnings: list[str] = []
        low_confidence_documents = 0

        for result in extraction_results:
            if result.confidence < 0.7 or result.issues:
                low_confidence_documents += 1
                self._write_review_note(result)

            for record in result.records:
                record.vendor = normalize_vendor_name(record.vendor)
                record.detected_category = classify_invoice(record, rules)

                fingerprint = (
                    record.vendor,
                    record.invoice_date.isoformat(),
                    record.source_path,
                    round(record.total_amount, 2),
                )
                if fingerprint in seen:
                    continue
                seen.add(fingerprint)

                if record.invoice_date > date.today():
                    warnings.append(f"future_date:{record.source_path}")
                if record.total_amount <= 0:
                    warnings.append(f"non_positive_total:{record.source_path}")

                normalized.append(record)

        summary = ValidationSummary(
            total_records=sum(len(result.records) for result in extraction_results),
            deduplicated_records=len(normalized),
            low_confidence_documents=low_confidence_documents,
            warnings=sorted(set(warnings)),
        )
        return normalized, summary

    def _write_review_note(self, result) -> None:
        note_path = self.review_dir / f"{Path(result.source_path).stem}.json"
        payload = {
            "source_path": result.source_path,
            "document_type": result.document_type,
            "confidence": result.confidence,
            "issues": result.issues,
            "record_count": len(result.records),
        }
        note_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def normalize_vendor_name(vendor: str) -> str:
    lowered = vendor.lower().strip()
    aliases = {
        "dm-drogerie markt d482": "dm-drogerie",
        "dm-drogerie markt": "dm-drogerie",
        "www.saturn.de e-commerc": "Saturn",
        "metro c & c neuss": "Metro",
        "trip.com internet": "Trip.com",
        "kfc kaarst": "KFC",
    }
    for raw, canonical in aliases.items():
        if raw in lowered:
            return canonical

    if lowered.isupper():
        return vendor.title()
    return vendor.strip()
