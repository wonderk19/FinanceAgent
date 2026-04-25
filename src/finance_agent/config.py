from __future__ import annotations

import json
from pathlib import Path


DEFAULT_RULES = {
    "vendor_categories": {
        "aldi": "Groceries",
        "lidl": "Groceries",
        "rewe": "Groceries",
        "edeka": "Groceries",
        "kaufland": "Groceries",
        "netto": "Groceries",
        "penny": "Groceries",
        "whole foods": "Groceries",
        "trader joe": "Groceries",
        "costco": "Groceries",
        "tesco": "Groceries",
        "walmart": "Groceries",
        "picnic": "Groceries",
        "amazon fresh": "Groceries",
        "american express": "Financial",
        "metro": "Metro",
        "forscherfreunde": "Education",
        "trip.com": "Trips",
        "saturn": "Electronics",
        "paypal": "Shopping",
        "kindle": "Subscriptions",
        "dm-drogerie": "Beauty",
        "uber eats": "Dining",
        "lieferando": "Dining",
        "deliveroo": "Dining",
        "doordash": "Dining",
        "wolt": "Dining",
        "mcdonald": "Dining",
        "kfc": "Dining",
        "starbucks": "Dining",
        "airbnb": "Trips",
        "booking.com": "Trips",
        "expedia": "Trips",
        "marriott": "Trips",
        "hilton": "Trips",
        "ryanair": "Trips",
        "lufthansa": "Trips",
        "easyjet": "Trips",
        "uber": "Transport",
        "bolt": "Transport",
        "deutsche bahn": "Transport",
        "bahn": "Transport",
        "shell": "Transport",
        "aral": "Transport",
        "esso": "Transport",
        "dm": "Household",
        "rossmann": "Household",
        "ikea": "Home",
        "hm home": "Home",
        "amazon": "Shopping",
        "etsy": "Shopping",
        "ikea": "Home",
        "mediamarkt": "Electronics",
        "saturn": "Electronics",
        "apple": "Electronics",
        "h&m": "Fashion",
        "zara": "Fashion",
        "uniqlo": "Fashion",
        "nike": "Fashion",
        "adidas": "Fashion",
        "zalando": "Fashion",
        "asos": "Fashion",
        "sephora": "Beauty",
        "douglas": "Beauty",
        "muller": "Beauty",
    },
    "category_keywords": {
        "Groceries": [
            "supermarket",
            "grocery",
            "groceries",
            "milk",
            "bread",
            "banana",
            "apfel",
            "gemuse",
            "obst",
        ],
        "Dining": [
            "restaurant",
            "pizza",
            "burger",
            "cafe",
            "coffee",
            "lunch",
            "dinner",
            "takeaway",
            "delivery",
        ],
        "Trips": [
            "flight",
            "hotel",
            "booking",
            "reservation",
            "check-in",
            "airbnb",
            "train ticket",
            "reise",
            "urlaub",
        ],
        "Fashion": [
            "dress",
            "shirt",
            "jeans",
            "sneakers",
            "hoodie",
            "jacket",
            "clothing",
            "fashion",
        ],
        "Transport": [
            "taxi",
            "uber",
            "fuel",
            "diesel",
            "petrol",
            "gasoline",
            "train",
            "bus",
            "parking",
        ],
        "Beauty": [
            "cosmetic",
            "makeup",
            "perfume",
            "skincare",
            "shampoo",
            "conditioner",
        ],
        "Household": [
            "detergent",
            "cleaner",
            "paper towel",
            "toilet paper",
            "soap",
        ],
        "Electronics": [
            "usb",
            "charger",
            "headphones",
            "laptop",
            "phone case",
            "adapter",
        ],
        "Home": [
            "furniture",
            "lamp",
            "storage",
            "home decor",
            "cushion",
            "kitchenware",
        ],
        "Health": [
            "pharmacy",
            "apotheke",
            "medicine",
            "medication",
            "vitamin",
            "supplement",
        ],
        "Subscriptions": [
            "subscription",
            "monthly plan",
            "annual plan",
            "membership",
            "premium",
            "streaming",
        ],
        "Office": [
            "notebook",
            "printer",
            "office",
            "stationery",
            "paper",
            "ink",
        ],
        "Education": [
            "school",
            "education",
            "course",
            "class",
            "lesson",
            "training",
            "forscherfreunde",
        ],
    },
    "item_categories": {
        "Groceries": {
            "vegetables": [
                "tomato", "lettuce", "vegetable", "potato", "spinach", "broccoli", "carrot", "onion",
                "pepper", "salad", "cucumber", "garlic", "ginger", "zucchini", "aubergine", "eggplant",
                "mushroom", "kale", "celery", "cabbage", "cauliflower", "leek", "pumpkin", "avocado",
                "spargel", "zwiebeln", "möhren", "mohren", "gurken", "gemuse", "knoblauch", "paprika",
                "spitzkohl", "kartoffeln",
            ],
            "fruit": [
                "apple", "banana", "orange", "fruit", "berry", "berries", "grape", "melon", "kiwi",
                "mango", "lime", "lemon", "pear", "peach", "plum", "pineapple", "mandarin", "apfel",
                "banane", "obst", "trauben", "bananen", "avocados",
            ],
            "dairy": [
                "milk", "yogurt", "butter", "cheese", "cream", "mozzarella", "quark", "joghurt",
                "kefir", "skyr", "vollmilch", "cheddar", "gouda", "schlagsahne", "kaese", "käse",
            ],
            "bread_bakery": [
                "bread", "bun", "cake", "croissant", "bagel", "toast", "roll", "baguette", "muffin",
                "brot", "brotchen", "laugenecke", "walnussbag",
            ],
            "meat_poultry": [
                "chicken", "beef", "pork", "turkey", "bacon", "mince", "huhn", "fleisch", "kotelett",
                "hähnchen", "hahnc", "rinderhack", "filet",
            ],
            "deli_coldcuts": [
                "sausage", "ham", "salami", "cold cuts", "wurst", "aufschnitt", "schinken", "lyoner",
            ],
            "snacks_sweets": [
                "chips", "chocolate", "cookie", "candy", "snack", "cracker", "popcorn", "nuts",
                "protein bar", "keks", "schokolade", "oreo", "griesson", "lindt", "lays", "bugles",
            ],
            "breakfast_cereal": [
                "cereal", "oats", "granola", "muesli", "müsli", "cornflakes", "porridge", "vitalis",
            ],
            "baking": [
                "flour", "mehl", "baking powder", "vanilla sugar", "yeast", "hefe", "cocoa powder",
                "sprinkles", "cake mix", "zucker", "kandis",
            ],
            "prepared_meals": [
                "sandwich", "wrap", "ready meal", "soup", "meal deal", "salad bowl", "sushi", "lasagna",
                "pizza", "dumpling", "tikka",
            ],
            "pantry_staples": [
                "rice", "pasta", "oil", "sauce", "beans", "salt", "sugar", "lentils", "spice", "vinegar",
                "rice cake", "nudeln", "reis", "tofu", "eggs", "egg", "protein", "tempeh", "ei", "eier",
                "water", "juice", "coffee", "tea", "cola", "soda", "sparkling water", "espresso",
                "wine", "beer", "smoothie", "saft", "wasser", "ketchup", "mustard", "mayo", "mayonnaise",
                "jam", "honey", "pesto", "dip", "spread", "soy sauce", "hot sauce", "linguine", "fusilli",
                "tomaten", "geschält",
            ],
            "other": [],
        }
    },
}


def load_rules(config_path: str | None) -> dict:
    if not config_path:
        return DEFAULT_RULES

    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with path.open("r", encoding="utf-8") as handle:
        loaded = json.load(handle)

    merged = DEFAULT_RULES | loaded
    merged["vendor_categories"] = {
        **DEFAULT_RULES["vendor_categories"],
        **loaded.get("vendor_categories", {}),
    }
    merged["item_categories"] = {
        **DEFAULT_RULES["item_categories"],
        **loaded.get("item_categories", {}),
    }
    merged["category_keywords"] = {
        **DEFAULT_RULES["category_keywords"],
        **loaded.get("category_keywords", {}),
    }
    return merged
