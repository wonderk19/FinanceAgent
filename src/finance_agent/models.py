from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass(slots=True)
class InvoiceItem:
    description: str
    amount: float
    category_hint: str | None = None


@dataclass(slots=True)
class InvoiceRecord:
    source_path: str
    vendor: str
    invoice_date: date
    total_amount: float
    currency: str = "EUR"
    detected_category: str = "Other"
    items: list[InvoiceItem] = field(default_factory=list)

    @property
    def month_key(self) -> str:
        return self.invoice_date.strftime("%Y-%m")

    @property
    def expense_display_label(self) -> str:
        return self.detected_category or "Other"
