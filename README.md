# FinanceAgent

FinanceAgent collects invoice exports from a folder or browser upload, extracts spend data, and generates:

- A monthly expense bar chart
- An expense-category pie chart
- A grocery-category pie chart based on invoice line items

## What This App Supports

- Invoice files in `.pdf`, `.txt`, `.json`, and `.csv`
- Vendor-based expense categorization
- Grocery subcategory analysis from line items
- Web upload workflow with chart previews and downloadable reports
- Output reports and charts written to `output/` for CLI runs

This version now includes a web interface. Email ingestion can be added next without changing the analysis layer.

## Token-Efficient Agent Pipeline

FinanceAgent now uses a local multi-agent pipeline designed to minimize token usage:

- `DocumentExtractionAgent`
  Extracts structured records from PDFs, receipts, and statements using deterministic parsers first.
- `DataNormalizationValidationAgent`
  Normalizes seller names, deduplicates records, validates totals and dates, and writes low-confidence files into a review queue.

Why this is token-efficient:

- extraction output is cached by file hash under `output/_agent_cache/extraction/`
- repeat runs do not re-extract identical documents
- low-confidence files are flagged in `output/_agent_cache/review_queue/`
- the current pipeline uses code-first parsing, so future LLM usage can be reserved only for difficult documents

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e .
```

## Expected Input Shapes

### JSON

```json
{
  "vendor": "REWE",
  "date": "2026-04-15",
  "total_amount": 42.90,
  "currency": "EUR",
  "items": [
    { "description": "Bananas", "amount": 3.20 },
    { "description": "Milk", "amount": 1.89 }
  ]
}
```

### CSV

Use columns such as:

```text
vendor,date,total_amount,currency
Amazon,2026-04-09,29.99,EUR
```

## Run The Web App

```bash
python run_web.py
```

Then open `http://127.0.0.1:5000` in your browser.

If you prefer, the package entry point still exists too:

```bash
python -m finance_agent.web
```

The web app lets you:

- Upload one or more invoices
- Optionally upload a custom rules JSON file
- View the three charts in the browser
- Download the generated CSV and markdown summary

Uploaded files and generated outputs are stored under `instance/runs/`.

The web app also shows a live dashboard automatically when data exists under:

- `data/live_invoices/`
- `instance/live_dashboard/`

## Sync Gmail Invoices

FinanceAgent can import invoice attachments from Gmail and refresh the live dashboard.

1. Create a Google Cloud desktop OAuth client and enable the Gmail API.
2. Put the downloaded OAuth client file in the project root as `credentials.json`.
3. Run:

```bash
python run_daily_sync.py
```

The first run opens a browser for Google sign-in and creates `token.json`.

After that, each sync:

- scans Gmail for invoice-like messages with attachments
- imports new PDF, TXT, JSON, and CSV attachments into `data/live_invoices/`
- refreshes the live dashboard artifacts under `instance/live_dashboard/`

Default Gmail query:

```text
in:anywhere -in:trash -in:spam has:attachment (invoice OR receipt OR bill OR order OR rechnung OR kassenbon OR einkauf OR edeka OR dm OR klarna OR ae)
```

You can override it:

```bash
python run_daily_sync.py --query "in:inbox has:attachment from:amazon.com invoice"
```

## Run The CLI

Put invoices under `data/invoices/`, then run:

```bash
finance-agent --input data/invoices --output output
```

Or with a custom categorization file:

```bash
finance-agent --input data/invoices --output output --config config/vendor_rules.sample.json
```

## Output

The app writes:

- `output/invoice_summary.csv`
- `output/analysis_summary.md`
- `output/monthly_expenses.png`
- `output/expense_categories.png`
- `output/grocery_categories.png`

## Notes

- PDF extraction quality depends on how much text is embedded in the invoice.
- Grocery pie charts are strongest when invoice line items are present.
- Vendor and grocery mappings are intentionally rules-based so they are easy to tune for your own stores.
