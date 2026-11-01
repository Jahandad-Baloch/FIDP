# packages/core/src/fidp_core/doctypes/_template/schema.py
"""Template: Typed Pydantic payload models and extraction envelope for a new document type."""

from datetime import date
from decimal import Decimal
from typing import Literal

from fidp_contracts.common import Contract, CurrencyCode
from fidp_contracts.results import ExtractionResult

# Define a unique string identifier matching the DocumentType enum entry
TEMPLATE_DOC_TYPE = "custom_document"


class CustomItem(Contract):
    """Repeating item (table row) in the document."""

    item_id: str | None = None
    description: str
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None


class CustomExtraction(Contract):
    """The structured data payload extracted by the LLM."""

    document_number: str | None = None
    issue_date: date | None = None
    party_name: str | None = None  # e.g., Vendor, Merchant, Issuer
    currency: CurrencyCode | None = None
    subtotal: Decimal | None = None
    tax_total: Decimal | None = None
    total_amount: Decimal | None = None
    items: list[CustomItem] = []


class CustomResult(ExtractionResult[CustomExtraction, Literal["custom_document"]]):
    """Versioned result envelope wrapping the extraction payload."""

    document_type: Literal["custom_document"] = "custom_document"
