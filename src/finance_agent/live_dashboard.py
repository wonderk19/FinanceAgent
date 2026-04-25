from __future__ import annotations

import csv
import json
from pathlib import Path

from .pipeline import run_analysis

ROOT_DIR = Path(__file__).resolve().parents[2]
LIVE_INPUT_DIR = ROOT_DIR / "data" / "live_invoices"
UPLOAD_LIBRARY_DIR = ROOT_DIR / "data" / "uploaded_invoices"
LIVE_OUTPUT_DIR = ROOT_DIR / "instance" / "live_dashboard"
STATE_DIR = ROOT_DIR / "instance" / "state"


def ensure_live_dirs() -> None:
    LIVE_INPUT_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    LIVE_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    STATE_DIR.mkdir(parents=True, exist_ok=True)


def load_live_dashboard_result() -> dict | None:
    ensure_live_dirs()

    refresh_live_dashboard()

    analysis_path = LIVE_OUTPUT_DIR / "analysis.json"
    summary_csv_path = LIVE_OUTPUT_DIR / "invoice_summary.csv"
    if not analysis_path.exists() or not summary_csv_path.exists():
        return None

    analysis = json.loads(analysis_path.read_text(encoding="utf-8"))
    with summary_csv_path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    invoice_count = len(rows)
    total_spend = round(sum(float(row["total_amount"]) for row in rows), 2)
    category_rows = build_percentage_rows(analysis["category_totals"])
    grocery_rows = build_percentage_rows(analysis["grocery_totals"])

    return {
        "mode": "live",
        "invoice_count": invoice_count,
        "total_spend": total_spend,
        "months": len(analysis["monthly_totals"]),
        "top_category": next(iter(analysis["category_totals"]), "None"),
        "monthly_totals": list(analysis["monthly_totals"].items()),
        "category_totals": list(analysis["category_totals"].items()),
        "grocery_totals": list(analysis["grocery_totals"].items()),
        "category_rows": category_rows,
        "grocery_rows": grocery_rows,
        "monthly_chart": build_live_asset_url("monthly_expenses.png"),
        "expense_chart": build_live_asset_url("expense_categories.png"),
        "grocery_chart": build_live_asset_url("grocery_categories.png"),
        "summary_file": "/live/analysis_summary.md",
        "csv_file": "/live/invoice_summary.csv",
    }


def build_percentage_rows(values: dict[str, float]) -> list[dict]:
    total = sum(values.values())
    rows = []
    for label, amount in values.items():
        pct = (amount / total * 100) if total else 0.0
        rows.append({"label": label, "amount": amount, "percent": pct})
    return rows


def build_live_asset_url(filename: str) -> str:
    path = LIVE_OUTPUT_DIR / filename
    stamp = int(path.stat().st_mtime) if path.exists() else 0
    return f"/live/{filename}?v={stamp}"


def refresh_live_dashboard() -> None:
    # The pipeline manifest makes this cheap when inputs have not changed.
    run_analysis([str(LIVE_INPUT_DIR), str(UPLOAD_LIBRARY_DIR)], str(LIVE_OUTPUT_DIR))
