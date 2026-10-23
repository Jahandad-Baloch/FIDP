# FILE: packages/contracts/src/fidp_contracts/doctypes/invoice.py
"""Invoice payload contract and typed envelope."""

from datetime import date
from decimal import Decimal
from typing import Literal

from ..common import Contract, CurrencyCode
from ..results import ExtractionResult
from .base import DocumentType


class InvoiceLineItem(Contract):
    description: str
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None


class InvoiceExtraction(Contract):
    vendor_name: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    currency: CurrencyCode | None = None
    subtotal: Decimal | None = None
    tax_total: Decimal | None = None
    total: Decimal | None = None
    line_items: list[InvoiceLineItem] = []


class InvoiceResult(ExtractionResult[InvoiceExtraction, Literal[DocumentType.INVOICE]]):
    document_type: Literal[DocumentType.INVOICE] = DocumentType.INVOICE
