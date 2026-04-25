from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from .classifier import classify_grocery_items, classify_invoice
from .models import InvoiceRecord


def analyze_records(records: list[InvoiceRecord], rules: dict) -> dict:
    monthly_totals: dict[str, float] = defaultdict(float)
    category_totals: dict[str, float] = defaultdict(float)
    grocery_totals: dict[str, float] = defaultdict(float)

    for record in records:
        record.detected_category = classify_invoice(record, rules)
        monthly_totals[record.month_key] += record.total_amount
        category_totals[record.expense_display_label] += record.total_amount

        grocery_breakdown = classify_grocery_items(record, rules)
        for category, amount in grocery_breakdown.items():
            grocery_totals[category] += amount

    return {
        "monthly_totals": dict(sorted(monthly_totals.items())),
        "category_totals": dict(sorted(category_totals.items(), key=lambda item: item[1], reverse=True)),
        "grocery_totals": dict(sorted(grocery_totals.items(), key=lambda item: item[1], reverse=True)),
    }


def write_outputs(records: list[InvoiceRecord], analysis: dict, output_dir: str) -> None:
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    write_invoice_summary(records, output_path / "invoice_summary.csv")
    write_analysis_summary(analysis, output_path / "analysis_summary.md")
    write_analysis_json(analysis, output_path / "analysis.json")

    save_bar_chart(
        analysis["monthly_totals"],
        output_path / "monthly_expenses.png",
        title="Monthly Expenses",
        ylabel="Amount",
    )
    save_pie_chart(
        analysis["category_totals"],
        output_path / "expense_categories.png",
        title="Expense Categories",
    )
    save_pie_chart(
        analysis["grocery_totals"],
        output_path / "grocery_categories.png",
        title="Grocery Categories",
    )


def write_invoice_summary(records: list[InvoiceRecord], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["source_path", "vendor", "invoice_date", "total_amount", "currency", "category"])
        for record in records:
            writer.writerow(
                [
                    record.source_path,
                    record.vendor,
                    record.invoice_date.isoformat(),
                    f"{record.total_amount:.2f}",
                    record.currency,
                    record.detected_category,
                ]
            )


def write_analysis_summary(analysis: dict, path: Path) -> None:
    lines = [
        "# Finance Agent Summary",
        "",
        "## Monthly totals",
    ]
    lines.extend(f"- {month}: {total:.2f}" for month, total in analysis["monthly_totals"].items())
    lines.append("")
    lines.append("## Expense categories")
    lines.extend(f"- {category}: {total:.2f}" for category, total in analysis["category_totals"].items())
    lines.append("")
    lines.append("## Grocery categories")
    if analysis["grocery_totals"]:
        lines.extend(f"- {category}: {total:.2f}" for category, total in analysis["grocery_totals"].items())
    else:
        lines.append("- No grocery line items found.")
    path.write_text("\n".join(lines), encoding="utf-8")


def write_analysis_json(analysis: dict, path: Path) -> None:
    path.write_text(json.dumps(analysis, indent=2), encoding="utf-8")


def save_bar_chart(values: dict[str, float], path: Path, title: str, ylabel: str) -> None:
    plt.figure(figsize=(10, 6))
    keys = list(values.keys()) or ["No data"]
    totals = list(values.values()) or [0.0]
    bars = plt.bar(keys, totals, color="#2D6A4F")
    plt.title(title)
    plt.ylabel(ylabel)
    plt.xticks(rotation=45, ha="right")
    plt.tight_layout()

    for bar, value in zip(bars, totals):
        plt.text(bar.get_x() + bar.get_width() / 2, bar.get_height(), f"{value:.0f}", ha="center", va="bottom")

    plt.savefig(path, dpi=160)
    plt.close()


def save_pie_chart(values: dict[str, float], path: Path, title: str) -> None:
    plt.figure(figsize=(9.5, 9.5))
    dataset = values or {"No data": 1.0}
    plt.pie(
        dataset.values(),
        labels=dataset.keys(),
        autopct="%1.1f%%",
        startangle=90,
    )
    plt.title(title)
    plt.tight_layout()
    plt.savefig(path, dpi=160)
    plt.close()
