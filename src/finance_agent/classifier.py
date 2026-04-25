from __future__ import annotations

from collections import defaultdict
import re

from .models import InvoiceRecord


def normalize(text: str) -> str:
    return text.strip().lower()


def contains_keyword(text: str, keyword: str) -> bool:
    normalized_text = normalize(text)
    normalized_keyword = normalize(keyword)
    if " " in normalized_keyword:
        return normalized_keyword in normalized_text
    return re.search(rf"\b{re.escape(normalized_keyword)}\b", normalized_text) is not None


def classify_invoice(record: InvoiceRecord, rules: dict) -> str:
    vendor = normalize(record.vendor)
    for keyword, category in rules.get("vendor_categories", {}).items():
        if keyword in vendor:
            return category

    scores: dict[str, int] = defaultdict(int)
    text_parts = [record.vendor, *(item.description for item in record.items)]
    searchable_text = " ".join(normalize(part) for part in text_parts)

    for category, keywords in rules.get("category_keywords", {}).items():
        for keyword in keywords:
            if contains_keyword(searchable_text, keyword):
                scores[category] += 1

    grocery_map = rules.get("item_categories", {}).get("Groceries", {})
    for item in record.items:
        description = normalize(item.description)
        for subcategory, keywords in grocery_map.items():
            if subcategory == "other":
                continue
            if any(contains_keyword(description, keyword) for keyword in keywords):
                scores["Groceries"] += 2
                break

    if scores:
        best_category = max(scores.items(), key=lambda pair: pair[1])
        if best_category[1] >= 2:
            return best_category[0]
    return infer_expense_fallback(record)


def classify_grocery_items(record: InvoiceRecord, rules: dict) -> dict[str, float]:
    if record.detected_category != "Groceries":
        return {}

    category_map = rules.get("item_categories", {}).get("Groceries", {})
    totals: dict[str, float] = defaultdict(float)

    for item in record.items:
        if should_skip_line_item(item.description):
            continue
        matched = False
        description = normalize(item.description)
        if item.category_hint:
            totals[item.category_hint] += item.amount
            continue
        for subcategory, keywords in category_map.items():
            if subcategory == "other":
                continue
            if any(contains_keyword(description, keyword) for keyword in keywords):
                totals[subcategory] += item.amount
                matched = True
                break
        if not matched:
            totals[infer_grocery_fallback(item.description)] += item.amount

    return clamp_breakdown_to_invoice_total(dict(totals), record.total_amount)


def should_skip_line_item(description: str) -> bool:
    text = normalize(description)
    summary_tokens = {
        "total",
        "subtotal",
        "sum",
        "summe",
        "gesamt",
        "mwst",
        "vat",
        "tax",
        "discount",
        "rabatt",
        "payment",
        "paid",
        "card",
        "visa",
        "mastercard",
        "change",
        "cash",
        "rounding",
        "deposit",
        "refund",
    }
    return any(token in text for token in summary_tokens)


def infer_expense_fallback(record: InvoiceRecord) -> str:
    text = " ".join([normalize(record.vendor), *(normalize(item.description) for item in record.items)])

    grocery_item_markers = {
        "hummus", "kombucha", "banana", "milk", "bread", "egg", "eggs", "pasta", "rice", "yogurt",
        "cheese", "coffee", "tea", "juice", "water", "apple", "vegetable", "fruit", "salad",
    }
    grocery_hits = sum(1 for marker in grocery_item_markers if marker in text)
    if grocery_hits >= 2:
        return "Groceries"

    fallback_patterns = [
        ("Trips", {"hotel", "flight", "air", "booking", "reservation", "check-in", "luggage", "reise"}),
        ("Dining", {"restaurant", "cafe", "coffee", "pizza", "burger", "takeaway", "delivery", "brunch"}),
        ("Transport", {"taxi", "uber", "bolt", "fuel", "diesel", "petrol", "parking", "train", "bus"}),
        ("Fashion", {"shirt", "dress", "jeans", "shoes", "sneaker", "hoodie", "jacket", "sock"}),
        ("Beauty", {"makeup", "cosmetic", "perfume", "serum", "skincare", "lipstick"}),
        ("Health", {"pharmacy", "apotheke", "tablet", "medicine", "vitamin", "supplement"}),
        ("Household", {"detergent", "cleaner", "tissue", "toilet paper", "dish soap", "trash bag"}),
        ("Home", {"lamp", "chair", "table", "storage", "cushion", "blanket", "pan", "plate"}),
        ("Electronics", {"charger", "cable", "adapter", "headphone", "laptop", "phone", "keyboard"}),
        ("Subscriptions", {"subscription", "membership", "premium", "plan", "streaming"}),
        ("Office", {"notebook", "printer", "stationery", "paper", "ink", "folder"}),
        ("Groceries", {"supermarket", "grocery", "fruit", "vegetable", "milk", "bread", "egg", "pasta"}),
    ]

    for category, keywords in fallback_patterns:
        if any(keyword in text for keyword in keywords):
            return category
    return "Misc"


def infer_grocery_fallback(description: str) -> str:
    text = normalize(description)
    fallback_patterns = [
        ("prepared_meals", {"meal", "bowl", "sushi", "wrap", "sandwich", "soup", "ready", "salad", "pizza", "dumpling"}),
        ("bread_bakery", {"pastry", "donut", "waffle", "pita", "tortilla", "bread", "bun", "roll"}),
        ("vegetables", {"herb", "garlic", "ginger", "cucumber", "pepper", "onion", "carrot", "tomato"}),
        ("fruit", {"lime", "lemon", "pear", "peach", "plum", "apple", "banana", "orange", "berry"}),
        ("dairy", {"cream cheese", "pudding", "custard", "dessert yogurt", "milk", "skyr", "yogurt"}),
        ("meat_poultry", {"chicken", "beef", "pork", "turkey", "mince", "bacon"}),
        ("deli_coldcuts", {"ham", "salami", "sausage", "cold cuts", "wurst", "schinken"}),
        ("breakfast_cereal", {"granola bar", "cereal", "granola", "muesli", "müsli", "oats", "porridge"}),
        ("baking", {"flour", "cake mix", "yeast", "vanilla sugar", "baking powder", "cocoa powder"}),
        ("pantry_staples", {"sauce", "spice", "rice", "pasta", "oil", "soup mix", "stock cube", "bean", "lentil", "tofu", "egg", "hummus", "drink", "kombucha", "lemonade", "matcha", "coconut water", "dip", "spread", "jam", "honey", "ketchup", "mustard", "salsa"}),
        ("snacks_sweets", {"wafer", "gummy", "trail mix", "chips", "chocolate", "cookie", "candy", "lays", "bugles"}),
    ]
    for category, keywords in fallback_patterns:
        if any(keyword in text for keyword in keywords):
            return category
    return "other"


def clamp_breakdown_to_invoice_total(totals: dict[str, float], invoice_total: float) -> dict[str, float]:
    if not totals or invoice_total <= 0:
        return totals

    breakdown_total = round(sum(totals.values()), 2)
    if breakdown_total <= invoice_total:
        return totals

    scale = invoice_total / breakdown_total
    scaled: dict[str, float] = {}
    categories = list(totals.items())

    running_total = 0.0
    for index, (category, amount) in enumerate(categories, start=1):
        if index == len(categories):
            scaled_amount = round(invoice_total - running_total, 2)
        else:
            scaled_amount = round(amount * scale, 2)
            running_total += scaled_amount
        scaled[category] = max(scaled_amount, 0.0)

    return {category: amount for category, amount in scaled.items() if amount > 0}
