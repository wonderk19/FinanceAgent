from __future__ import annotations

import hashlib
import secrets
from pathlib import Path

from flask import Flask, abort, render_template, request, send_from_directory, url_for

from .live_dashboard import LIVE_INPUT_DIR, LIVE_OUTPUT_DIR, UPLOAD_LIBRARY_DIR, load_live_dashboard_result
from .pipeline import run_analysis

ALLOWED_EXTENSIONS = {".pdf", ".txt", ".json", ".csv"}


def create_app() -> Flask:
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024

    instance_root = Path(app.instance_path)
    instance_root.mkdir(parents=True, exist_ok=True)

    @app.get("/")
    def index():
        return render_template("index.html", result=load_live_dashboard_result(), combined_result=None, error=None)

    @app.post("/analyze")
    def analyze():
        uploaded_files = request.files.getlist("invoices")
        config_file = request.files.get("config")

        if not uploaded_files or all(not file.filename for file in uploaded_files):
            return render_template("index.html", result=None, error="Upload at least one invoice file.")

        run_id = secrets.token_hex(8)
        run_root = instance_root / "runs" / run_id
        input_dir = run_root / "input"
        output_dir = run_root / "output"
        input_dir.mkdir(parents=True, exist_ok=True)
        output_dir.mkdir(parents=True, exist_ok=True)

        saved_count = 0
        for storage in uploaded_files:
            if not storage or not storage.filename:
                continue
            safe_name = sanitize_filename(storage.filename)
            if Path(safe_name).suffix.lower() not in ALLOWED_EXTENSIONS:
                continue
            saved_path = input_dir / safe_name
            storage.save(saved_path)
            copy_into_upload_library(saved_path)
            saved_count += 1

        if saved_count == 0:
            return render_template(
                "index.html",
                result=None,
                error="No supported files were uploaded. Use PDF, TXT, JSON, or CSV invoices.",
            )

        config_path = None
        if config_file and config_file.filename:
            config_name = sanitize_filename(config_file.filename)
            config_path = str(run_root / config_name)
            config_file.save(config_path)

        try:
            records, analysis = run_analysis(str(input_dir), str(output_dir), config_path)
        except Exception as exc:  # pragma: no cover - UI fallback
            return render_template("index.html", result=None, error=f"Analysis failed: {exc}")

        # Keep the live dashboard in sync with uploads (plus Gmail imports).
        try:
            run_analysis([str(LIVE_INPUT_DIR), str(UPLOAD_LIBRARY_DIR)], str(LIVE_OUTPUT_DIR))
        except Exception:
            pass
        combined_result = load_live_dashboard_result()

        result = {
            "mode": "upload",
            "run_id": run_id,
            "invoice_count": len(records),
            "total_spend": round(sum(record.total_amount for record in records), 2),
            "months": len(analysis["monthly_totals"]),
            "top_category": next(iter(analysis["category_totals"]), "None"),
            "monthly_totals": list(analysis["monthly_totals"].items()),
            "category_totals": list(analysis["category_totals"].items()),
            "grocery_totals": list(analysis["grocery_totals"].items()),
            "category_rows": build_percentage_rows(analysis["category_totals"]),
            "grocery_rows": build_percentage_rows(analysis["grocery_totals"]),
            "monthly_chart": build_run_asset_url(run_id, output_dir / "monthly_expenses.png", "monthly_expenses.png"),
            "expense_chart": build_run_asset_url(run_id, output_dir / "expense_categories.png", "expense_categories.png"),
            "grocery_chart": build_run_asset_url(run_id, output_dir / "grocery_categories.png", "grocery_categories.png"),
            "summary_file": url_for("run_file", run_id=run_id, filename="analysis_summary.md"),
            "csv_file": url_for("run_file", run_id=run_id, filename="invoice_summary.csv"),
        }
        return render_template("index.html", result=result, combined_result=combined_result, error=None)

    @app.get("/runs/<run_id>/<path:filename>")
    def run_file(run_id: str, filename: str):
        output_dir = instance_root / "runs" / run_id / "output"
        if not output_dir.exists():
            abort(404)
        return send_from_directory(output_dir, filename)

    @app.get("/live/<path:filename>")
    def live_file(filename: str):
        if not LIVE_OUTPUT_DIR.exists():
            abort(404)
        return send_from_directory(LIVE_OUTPUT_DIR, filename)

    return app


def copy_into_upload_library(path: Path) -> None:
    UPLOAD_LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    target = UPLOAD_LIBRARY_DIR / f"{digest}{path.suffix.lower()}"
    if target.exists():
        return
    target.write_bytes(path.read_bytes())


def sanitize_filename(filename: str) -> str:
    sanitized = "".join(char if char.isalnum() or char in {".", "-", "_"} else "_" for char in filename)
    return sanitized or "upload.dat"


def build_percentage_rows(values: dict[str, float]) -> list[dict]:
    total = sum(values.values())
    rows = []
    for label, amount in values.items():
        pct = (amount / total * 100) if total else 0.0
        rows.append({"label": label, "amount": amount, "percent": pct})
    return rows


def build_run_asset_url(run_id: str, path: Path, filename: str) -> str:
    stamp = int(path.stat().st_mtime) if path.exists() else 0
    return url_for("run_file", run_id=run_id, filename=filename, v=stamp)


def main() -> None:
    app = create_app()
    app.run(debug=True, host="127.0.0.1", port=5000)


if __name__ == "__main__":
    main()
