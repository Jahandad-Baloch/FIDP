from decimal import Decimal
from typing import Literal
from fidp_contracts.common import Contract
from fidp_contracts.results import ExtractionResult
from .base import DocumentType


class PurchaseOrderItem(Contract):
    description: str
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    total_price: Decimal | None = None


class PurchaseOrderExtraction(Contract):
    po_number: str | None = None
    vendor_name: str | None = None
    total_amount: Decimal | None = None
    items: list[PurchaseOrderItem] = []


class PurchaseOrderResult(
    ExtractionResult[PurchaseOrderExtraction, Literal[DocumentType.PURCHASE_ORDER]]
):
    document_type: Literal[DocumentType.PURCHASE_ORDER] = DocumentType.PURCHASE_ORDER
