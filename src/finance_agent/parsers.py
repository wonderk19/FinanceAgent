from __future__ import annotations

import csv
import json
import re
from datetime import datetime
from pathlib import Path

from pypdf import PdfReader

from .models import InvoiceItem, InvoiceRecord

DATE_PATTERNS = ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%Y/%m/%d")
AMOUNT_PATTERN = re.compile(r"(?<!\d)(\d+[.,]\d{2})(?!\d)")
SPLIT_EURO_PATTERN = re.compile(r"(?<!\d)(\d{1,3})\s*[\r\n]+\s*(\d{2})(?!\d)")
VENDOR_PATTERN = re.compile(r"(vendor|merchant|store)[:\s]+(.+)", re.IGNORECASE)
DATE_PATTERN = re.compile(
    r"(date|invoice date|order date|purchase date|transaction date|booking date)[:\s]+([0-9./-]+)",
    re.IGNORECASE,
)
TOTAL_PATTERN = re.compile(r"(total|amount due|summe|gesamt)[:\s]+(?:EUR|€|\$)?\s*([0-9.,]+)", re.IGNORECASE)
GENERIC_DATE_PATTERN = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{2}\.\d{2}\.\d{4}|\d{2}/\d{2}/\d{4}|\d{4}/\d{2}/\d{2})\b")
COMPACT_DATE_PATTERN = re.compile(r"\b(\d{2})(\d{2})(\d{4})\b")
NAMED_DATE_PATTERN = re.compile(
    r"\b(\d{1,2})\s+(january|february|march|april|may|june|july|august|september|october|november|december|"
    r"janvier|fevrier|février|mars|avril|mai|juin|juillet|aout|août|septembre|octobre|novembre|decembre|décembre|"
    r"januar|februar|märz|maerz|april|mai|juni|juli|august|september|oktober|november|dezember)\s+(\d{4})\b",
    re.IGNORECASE,
)
MONTH_NAMES = {
    "january": 1, "janvier": 1, "januar": 1,
    "february": 2, "fevrier": 2, "février": 2, "februar": 2,
    "march": 3, "mars": 3, "märz": 3, "maerz": 3,
    "april": 4, "avril": 4,
    "may": 5, "mai": 5,
    "june": 6, "juin": 6, "juni": 6,
    "july": 7, "juillet": 7, "juli": 7,
    "august": 8, "aout": 8, "août": 8,
    "september": 9, "septembre": 9,
    "october": 10, "octobre": 10, "oktober": 10,
    "november": 11, "novembre": 11,
    "december": 12, "decembre": 12, "décembre": 12, "dezember": 12,
}
SUPPORTED_DOCUMENT_SUFFIXES = {".pdf", ".txt", ".json", ".csv", ".png", ".jpg", ".jpeg", ".webp"}
IMAGE_DOCUMENT_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def parse_invoices(input_dir: str) -> list[InvoiceRecord]:
    records: list[InvoiceRecord] = []
    for path in sorted(Path(input_dir).rglob("*")):
        if not is_supported_document(path):
            continue
        records.extend(parse_document(path))
    return records


def parse_document(path: Path) -> list[InvoiceRecord]:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return parse_json_invoice(path)
    if suffix == ".csv":
        return parse_csv_invoice(path)
    if suffix == ".txt":
        return [parse_text_invoice(path)]
    if suffix == ".pdf":
        return parse_pdf_records(path)
    if suffix in IMAGE_DOCUMENT_SUFFIXES:
        return [parse_image_invoice(path)]
    return []


def is_supported_document(path: Path) -> bool:
    return path.is_file() and not path.name.startswith(".") and path.suffix.lower() in SUPPORTED_DOCUMENT_SUFFIXES


def parse_json_invoice(path: Path) -> list[InvoiceRecord]:
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)

    payload = data if isinstance(data, list) else [data]
    return [record_from_mapping(path, entry) for entry in payload]


def parse_csv_invoice(path: Path) -> list[InvoiceRecord]:
    records: list[InvoiceRecord] = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            records.append(record_from_mapping(path, row))
    return records


def parse_text_invoice(path: Path) -> InvoiceRecord:
    text = path.read_text(encoding="utf-8", errors="ignore")
    return record_from_text(path, text)


def parse_pdf_invoice(path: Path) -> InvoiceRecord:
    return parse_pdf_records(path)[0]


def parse_pdf_records(path: Path) -> list[InvoiceRecord]:
    reader = PdfReader(str(path))
    page_texts = [page.extract_text() or "" for page in reader.pages]
    text = "\n".join(page_texts)
    if is_amex_statement(text, path):
        return parse_amex_statement_records(path, page_texts, text)
    return [record_from_text(path, text)]


def parse_image_invoice(path: Path) -> InvoiceRecord:
    return InvoiceRecord(
        source_path=str(path),
        vendor=path.stem,
        invoice_date=infer_date_from_filename(path),
        total_amount=0.0,
        items=[],
    )


def record_from_mapping(path: Path, data: dict) -> InvoiceRecord:
    items = []
    raw_items = data.get("items") or []
    for item in raw_items:
        if isinstance(item, dict):
            items.append(
                InvoiceItem(
                    description=str(item.get("description", "Unknown")),
                    amount=float(item.get("amount", 0.0)),
                    category_hint=item.get("category"),
                )
            )

    vendor = str(data.get("vendor") or data.get("merchant") or path.stem)
    invoice_date = parse_date(str(data.get("date") or data.get("invoice_date") or datetime.today().date()))
    total_amount = float(data.get("total_amount") or data.get("total") or sum(item.amount for item in items))
    currency = str(data.get("currency") or "EUR")
    return InvoiceRecord(
        source_path=str(path),
        vendor=vendor,
        invoice_date=invoice_date,
        total_amount=total_amount,
        currency=currency,
        items=items,
    )


def record_from_text(path: Path, text: str) -> InvoiceRecord:
    if is_amex_statement(text, path):
        return parse_amex_statement(path, text)

    vendor_match = VENDOR_PATTERN.search(text)
    date_match = DATE_PATTERN.search(text)
    total_match = TOTAL_PATTERN.search(text)

    vendor = extract_vendor(path, text, vendor_match.group(2).strip() if vendor_match else None)
    invoice_date = extract_best_date(path, text, date_match.group(2) if date_match else None)
    items = extract_items(text)
    total_amount = extract_best_total(text, total_match.group(2) if total_match else None, items)

    if total_amount == 0.0 and items:
        total_amount = round(sum(item.amount for item in items), 2)

    return InvoiceRecord(
        source_path=str(path),
        vendor=vendor,
        invoice_date=invoice_date,
        total_amount=total_amount,
        items=items,
    )


def parse_amex_statement(path: Path, text: str) -> InvoiceRecord:
    records = parse_amex_statement_records(path, text.split("\n"), text)
    if records:
        return records[0]
    invoice_date = extract_best_date(path, text, None)
    return InvoiceRecord(source_path=str(path), vendor="American Express", invoice_date=invoice_date, total_amount=0.0, items=[])


def parse_amex_statement_records(path: Path, page_texts: list[str], full_text: str) -> list[InvoiceRecord]:
    records: list[InvoiceRecord] = []

    for page_text in page_texts:
        lines = [line.strip() for line in page_text.splitlines() if line.strip()]
        transactions = extract_amex_transactions_from_page(lines)
        amounts = extract_amex_amounts_from_page(lines, len(transactions))

        for transaction, amount in zip(transactions, amounts):
            vendor = canonicalize_amex_merchant(transaction["merchant"])
            if is_filtered_amex_grocery_vendor(vendor):
                continue
            records.append(
                InvoiceRecord(
                    source_path=str(path),
                    vendor=vendor,
                    invoice_date=transaction["date"],
                    total_amount=amount,
                    items=[],
                )
            )

    if records:
        return records

    invoice_date = extract_best_date(path, full_text, None)
    return [InvoiceRecord(source_path=str(path), vendor="American Express", invoice_date=invoice_date, total_amount=0.0, items=[])]


def extract_amex_transactions_from_page(lines: list[str]) -> list[dict]:
    transactions: list[dict] = []
    i = 0
    while i + 6 < len(lines):
        if is_amex_date_token(lines, i) and is_amex_date_token(lines, i + 3):
            merchant = lines[i + 6]
            if is_valid_amex_merchant_line(merchant):
                try:
                    booking_date = parse_date(f"{lines[i+3]}.{lines[i+5]}.20{lines[i+5+0] and ''}")
                except Exception:
                    booking_date = None
                transaction_date = parse_amex_date_components(lines[i + 3], lines[i + 5], infer_amex_year(lines))
                transactions.append({"merchant": merchant, "date": transaction_date})
                i += 7
                continue
        i += 1
    return transactions


def extract_amex_amounts_from_page(lines: list[str], expected_count: int) -> list[float]:
    if expected_count == 0:
        return []

    start_index = max((idx for idx, line in enumerate(lines) if line.lower() == "datum"), default=0)
    end_index = len(lines)
    for idx in range(start_index, len(lines)):
        lowered = lines[idx].lower()
        if "payback american express karte" in lowered or "saldo des laufenden monats" in lowered:
            end_index = idx
            break

    amount_lines = [
        parse_amount(line)
        for line in lines[start_index:end_index]
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})*,\d{2}", line)
    ]
    if len(amount_lines) >= expected_count:
        return amount_lines[-expected_count:]
    return amount_lines


def is_amex_date_token(lines: list[str], index: int) -> bool:
    return (
        index + 2 < len(lines)
        and re.fullmatch(r"\d{2}", lines[index]) is not None
        and lines[index + 1] == "."
        and re.fullmatch(r"\d{2}", lines[index + 2]) is not None
    )


def infer_amex_year(lines: list[str]) -> int:
    joined = " ".join(lines)
    match = re.search(r"vom\s+\d{2}\s+\.\s+\d{2}\s+\.\s+(\d{2})\s+bis\s+\d{2}\s+\.\s+\d{2}\s+\.\s+(\d{2})", joined)
    if match:
        return 2000 + int(match.group(2))
    date_candidates = COMPACT_DATE_PATTERN.findall(joined)
    if date_candidates:
        return int(date_candidates[0][2])
    generic_dates = GENERIC_DATE_PATTERN.findall(joined)
    if generic_dates:
        return parse_date(generic_dates[0]).year
    return datetime.today().year


def parse_amex_date_components(day: str, month: str, year: int):
    return datetime(year, int(month), int(day)).date()


def is_valid_amex_merchant_line(line: str) -> bool:
    lowered = line.lower()
    blocked = (
        "zahlung/überweisung",
        "gutschrift",
        "american express",
        "betrag eur",
        "monatsabrechnung",
        "saldo",
        "kontakt",
        "karten-nr",
        "angefertigt für",
    )
    if any(token in lowered for token in blocked):
        return False
    return re.search(r"[a-zA-Z]", line) is not None


def canonicalize_amex_merchant(merchant: str) -> str:
    lowered = merchant.lower()
    if "amazon" in lowered or "amzn" in lowered:
        return "Amazon"
    if "trip.com" in lowered:
        return "Trip.com"
    if "saturn" in lowered:
        return "Saturn"
    if "metro" in lowered:
        return "Metro"
    if "forscherfreunde" in lowered:
        return "Forscherfreunde"
    if "paypal" in lowered:
        return "PayPal"
    if "kindle" in lowered:
        return "Kindle"
    if "dm-drogerie" in lowered:
        return "dm-drogerie"
    if "american express" in lowered:
        return "American Express"
    merchant = re.sub(r"\s{2,}.*$", "", merchant).strip()
    return merchant.title() if merchant.isupper() else merchant


def is_filtered_amex_grocery_vendor(vendor: str) -> bool:
    lowered = vendor.lower()
    grocery_vendors = (
        "edeka",
        "rewe",
        "lidl",
        "aldi",
        "penny",
        "netto",
        "neukauf",
        "picnic",
        "e-center",
        "e center",
        "ecenter",
    )
    return any(name in lowered for name in grocery_vendors)


def extract_items(text: str) -> list[InvoiceItem]:
    items: list[InvoiceItem] = []
    context_lines: list[str] = []
    summary_section = False

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if starts_summary_section(stripped):
            summary_section = True
        if summary_section:
            continue
        if should_skip_line(stripped):
            continue
        amount_matches = list(AMOUNT_PATTERN.finditer(stripped))
        if not amount_matches:
            if looks_like_description(stripped):
                context_lines.append(stripped)
                context_lines = context_lines[-3:]
            continue
        amount = parse_amount(amount_matches[-1].group(1))
        description = extract_item_description(stripped, amount_matches, context_lines)
        if is_invalid_item_description(description):
            context_lines.clear()
            continue
        if len(description) < 2:
            context_lines.clear()
            continue
        items.append(InvoiceItem(description=description, amount=amount))
        context_lines.clear()
    return items


def extract_best_date(path: Path, text: str, matched_date: str | None):
    candidates = []
    if matched_date:
        candidates.append(matched_date)
    candidates.extend(GENERIC_DATE_PATTERN.findall(text))
    candidates.extend(re.findall(r"\d{4}-\d{2}-\d{2}|\d{2}\.\d{2}\.\d{4}", path.stem))
    for day, month, year in COMPACT_DATE_PATTERN.findall(path.stem):
        candidates.append(f"{day}.{month}.{year}")
    for day, month_name, year in NAMED_DATE_PATTERN.findall(text):
        month = MONTH_NAMES.get(month_name.lower())
        if month:
            candidates.append(f"{int(day):02d}.{month:02d}.{year}")

    parsed_candidates = []
    for candidate in candidates:
        try:
            parsed_candidates.append(parse_date(candidate))
        except ValueError:
            continue

    if parsed_candidates:
        return min(parsed_candidates)
    return datetime.today().date()


def extract_best_total(text: str, matched_total: str | None, items: list[InvoiceItem]) -> float:
    if matched_total:
        return parse_amount(matched_total)

    keyword_patterns = [
        r"gesamtbetrag.*?(\d+[.,]\d{2})",
        r"gesamtbetrag.*?(\d{1,3})\s+(\d{2})",
        r"summe.*?(\d+[.,]\d{2})",
        r"betrag eur.*?(\d+[.,]\d{2})",
        r"mastercard\s+(\d+[.,]\d{2})",
        r"zahlung erfolgt.*?betrag eur\s+(\d+[.,]\d{2})",
    ]
    lowered = " ".join(text.lower().split())
    for pattern in keyword_patterns:
        match = re.search(pattern, lowered, re.IGNORECASE)
        if not match:
            continue
        if len(match.groups()) == 2:
            return float(f"{match.group(1)}.{match.group(2)}")
        return parse_amount(match.group(1))

    split_matches = SPLIT_EURO_PATTERN.findall(text)
    if items and split_matches:
        item_sum = round(sum(item.amount for item in items), 2)
        candidates = [float(f"{whole}.{cents}") for whole, cents in split_matches]
        close_candidates = [value for value in candidates if abs(value - item_sum) <= 5]
        if close_candidates:
            return min(close_candidates, key=lambda value: abs(value - item_sum))

    return max((parse_amount(value) for value in AMOUNT_PATTERN.findall(text)), default=0.0)


def items_total_difference(record: InvoiceRecord) -> float:
    if not record.items or record.total_amount <= 0:
        return 0.0
    item_total = round(sum(item.amount for item in record.items), 2)
    return round(abs(item_total - round(record.total_amount, 2)), 2)


def extract_amex_total(text: str) -> float:
    normalized = " ".join(text.split())
    patterns = [
        r"zu zahlender betrag\s+in eur.*?(\d{1,3}(?:\.\d{3})*,\d{2})",
        r"neuer saldo\s+in eur.*?(\d{1,3}(?:\.\d{3})*,\d{2})",
        r"saldo des laufenden monats.*?(\d{1,3}(?:\.\d{3})*,\d{2})",
    ]
    for pattern in patterns:
        match = re.search(pattern, normalized, re.IGNORECASE)
        if match:
            return parse_amount(match.group(1))

    thousands_amounts = re.findall(r"\d{1,3}(?:\.\d{3})*,\d{2}", normalized)
    if thousands_amounts:
        return max(parse_amount(value) for value in thousands_amounts)
    return max((parse_amount(value) for value in AMOUNT_PATTERN.findall(text)), default=0.0)


def infer_date_from_filename(path: Path):
    for token in re.findall(r"\d{4}-\d{2}-\d{2}|\d{2}\.\d{2}\.\d{4}", path.stem):
        try:
            return parse_date(token)
        except ValueError:
            continue
    return datetime.today().date()


def parse_date(raw: str):
    for pattern in DATE_PATTERNS:
        try:
            return datetime.strptime(raw.strip(), pattern).date()
        except ValueError:
            continue
    return datetime.fromisoformat(raw.strip()).date()


def parse_amount(raw: str) -> float:
    cleaned = raw.replace("€", "").replace("$", "").replace(" ", "")
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    else:
        cleaned = cleaned.replace(",", ".")
    return float(cleaned)


def should_skip_line(line: str) -> bool:
    lowered = line.lower()
    blocked = (
        "total",
        "subtotal",
        "summe",
        "gesamt",
        "mwst",
        "vat",
        "tax",
        "payment",
        "paid",
        "change",
        "card",
        "mastercard",
        "visa",
        "cash",
        "coupon",
        "leergut",
        "beleg frischfleisch",
    )
    return any(token in lowered for token in blocked)


def looks_like_description(text: str) -> bool:
    lowered = text.lower().strip()
    if len(lowered) < 3:
        return False
    if not re.search(r"[a-zA-ZäöüÄÖÜ]", lowered):
        return False
    if is_quantity_like(lowered):
        return False
    blocked = {
        "dein bon",
        "outlook",
        "from",
        "date",
        "to",
        "bestellnr",
        "hinzugefügt",
        "pfand",
        "zwischensumme",
        "gesamtbetrag",
        "mwst",
        "lieferadresse",
        "kundenservice",
        "datum",
        "uhrzeit",
        "beleg-nr",
        "bezahlung",
        "mastercard",
        "betrag eur",
        "zahlung erfolgt",
        "vielen dank",
        "öffnungszeiten",
    }
    return lowered not in blocked


def extract_vendor(path: Path, text: str, matched_vendor: str | None) -> str:
    if matched_vendor:
        return matched_vendor

    lowered = text.lower()
    stem = path.stem.lower()
    if is_amex_statement(text, path):
        return "American Express"
    if "picnic" in lowered or "picnic" in stem:
        return "Picnic"
    if "e-center" in lowered or "edeka" in lowered:
        return "Edeka"
    if "amazon" in lowered or "amazon" in stem:
        return "Amazon"
    return path.stem


def starts_summary_section(text: str) -> bool:
    lowered = text.lower()
    markers = (
        "posten:",
        "summe",
        "gesamtbetrag",
        "mastercard",
        "bezahlung",
        "zahlung erfolgt",
        "mwst",
        "punktestand",
        "datum uhrzeit",
        "vielen dank",
    )
    return any(marker in lowered for marker in markers)


def extract_item_description(line: str, amount_matches: list[re.Match[str]], context_lines: list[str]) -> str:
    last_match = amount_matches[-1]
    prefix = line[: last_match.start()].strip(" -:")

    # On receipt lines with multiple amounts, prefer the text between the previous
    # amount and the final amount because it usually contains the product name.
    if len(amount_matches) >= 2:
        prev_match = amount_matches[-2]
        middle = line[prev_match.end() : last_match.start()].strip(" -:")
        if looks_like_description(middle) and not is_generic_price_label(middle):
            return middle

    if looks_like_description(prefix) and not is_generic_price_label(prefix):
        return prefix

    for candidate in reversed(context_lines):
        if looks_like_description(candidate) and not is_generic_price_label(candidate):
            return candidate
    return prefix


def is_generic_price_label(text: str) -> bool:
    lowered = normalize_compact(text)
    generic_labels = {"jetzt", "2fur", "3fur", "aktion", "rabatt", "angebot"}
    return lowered in generic_labels


def is_invalid_item_description(text: str) -> bool:
    lowered = normalize_compact(text)
    invalid_tokens = {
        "date",
        "to",
        "from",
        "uhrzeit",
        "datum",
        "belegnr",
        "aszeit",
        "aid",
        "betrageur",
        "kunde",
        "filiale",
        "bon",
        "posten",
        "coupon",
        "leergut",
    }
    return (
        lowered in invalid_tokens
        or lowered.startswith("41564")
        or lowered.startswith("kgx")
        or lowered.startswith("2x")
        or lowered.startswith("3x")
        or "belegfrischfleisch" in lowered
        or is_quantity_like(text)
    )


def normalize_compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def is_quantity_like(text: str) -> bool:
    lowered = text.lower().strip()
    return re.fullmatch(r"\d+(?:[.,]\d+)?\s*(g|kg|ml|l|stuck|stück|x)", lowered) is not None


def is_amex_statement(text: str, path: Path) -> bool:
    stem = path.stem.lower()
    # Treat only actual AmEx statement exports as statements. Many normal receipts
    # include "American Express" as a payment method, which should *not* trigger
    # the statement parser.
    if "american_express" in stem or "americanexpress" in stem:
        return True

    lowered = text.lower()
    if "american express" not in lowered:
        return False

    statement_markers = (
        "payback american express karte",
        "monatsabrechnung",
        "saldo des laufenden monats",
        "zu zahlender betrag",
        "neuer saldo",
        "angefertigt für",
        "karten-nr",
    )
    return any(marker in lowered for marker in statement_markers)
