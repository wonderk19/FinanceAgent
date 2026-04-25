from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .config import load_rules
from .extraction_agent import DocumentExtractionAgent
from .llm_difficult_document_agent import DifficultDocumentAgent
from .normalization_agent import DataNormalizationValidationAgent
from .parsers import is_supported_document, items_total_difference
from .report import analyze_records, write_outputs


def run_analysis(input_dir: str | list[str], output_dir: str, config_path: str | None = None) -> tuple[list, dict]:
    input_dirs = [input_dir] if isinstance(input_dir, str) else list(input_dir)
    input_paths = [Path(path) for path in input_dirs]
    missing = [str(path) for path in input_paths if not path.exists()]
    if missing:
        raise FileNotFoundError(f"Input folder does not exist: {', '.join(missing)}")

    rules = load_rules(config_path)
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    manifest = build_input_manifest(input_paths, rules, config_path)
    manifest_path = output_path / "_agent_cache" / "run_manifest.json"
    previous_manifest = load_json_file(manifest_path)
    if previous_manifest == manifest:
        cached_records = load_records_from_summary(output_path / "invoice_summary.csv")
        cached_analysis = load_json_file(output_path / "analysis.json")
        if cached_records is not None and cached_analysis is not None:
            return cached_records, cached_analysis

    extraction_agent = DocumentExtractionAgent(output_path / "_agent_cache" / "extraction")
    difficult_document_agent = DifficultDocumentAgent(output_path / "_agent_cache" / "llm_fallback")
    normalization_agent = DataNormalizationValidationAgent(output_path / "_agent_cache" / "review_queue")

    extraction_results = []
    for input_path in input_paths:
        for path in sorted(input_path.rglob("*")):
            if not is_supported_document(path):
                continue
            result = extraction_agent.extract(path)
            if should_use_difficult_document_agent(result):
                refined = difficult_document_agent.refine(path, result)
                if refined is not None and is_refined_result_usable(refined):
                    result = refined
            extraction_results.append(result)

    records, validation_summary = normalization_agent.normalize_and_validate(extraction_results, rules)
    analysis = analyze_records(records, rules)
    write_outputs(records, analysis, output_dir)
    write_agent_summary(output_path, extraction_results, validation_summary)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return records, analysis


def write_agent_summary(output_path: Path, extraction_results: list, validation_summary) -> None:
    payload = {
        "documents_processed": len(extraction_results),
        "cache_hits": sum(1 for result in extraction_results if result.cache_hit),
        "low_confidence_documents": validation_summary.low_confidence_documents,
        "validation_warnings": validation_summary.warnings,
        "documents": [
            {
                "source_path": result.source_path,
                "document_type": result.document_type,
                "confidence": result.confidence,
                "issues": result.issues,
                "record_count": len(result.records),
                "cache_hit": result.cache_hit,
                "used_llm_fallback": result.used_llm_fallback,
            }
            for result in extraction_results
        ],
    }
    (output_path / "agent_summary.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")


def build_input_manifest(input_paths: list[Path], rules: dict, config_path: str | None) -> dict:
    files = []
    for input_path in input_paths:
        for path in sorted(input_path.rglob("*")):
            if not is_supported_document(path):
                continue
            stat = path.stat()
            files.append(
                {
                    "root": str(input_path.resolve()),
                    "path": str(path.relative_to(input_path)),
                    "size": stat.st_size,
                    "mtime_ns": stat.st_mtime_ns,
                }
            )
    rules_hash = hashlib.sha256(json.dumps(rules, sort_keys=True).encode("utf-8")).hexdigest()
    return {
        "input_dirs": [str(path.resolve()) for path in input_paths],
        "config_path": config_path,
        "rules_hash": rules_hash,
        "files": files,
    }


def load_json_file(path: Path):
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def load_records_from_summary(path: Path):
    if not path.exists():
        return None
    from csv import DictReader
    from datetime import date

    from .models import InvoiceRecord

    with path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(DictReader(handle))

    return [
        InvoiceRecord(
            source_path=row["source_path"],
            vendor=row["vendor"],
            invoice_date=date.fromisoformat(row["invoice_date"]),
            total_amount=float(row["total_amount"]),
            currency=row.get("currency", "EUR"),
            detected_category=row.get("category", "Other"),
            items=[],
        )
        for row in rows
    ]


def should_use_difficult_document_agent(result) -> bool:
    issue_triggers = {
        "vendor_fell_back_to_filename",
        "statement_not_split_into_transactions",
        "non_positive_total_detected",
        "receipt_total_mismatch_items_sum",
    }
    return (
        result.confidence < 0.85
        or any(issue in issue_triggers for issue in result.issues)
        or any(items_total_difference(record) > 0.1 for record in result.records)
    )


def is_refined_result_usable(result) -> bool:
    if not result.records:
        return False
    if any(not record.vendor.strip() for record in result.records):
        return False
    if any(record.total_amount <= 0 for record in result.records):
        return False
    return True
