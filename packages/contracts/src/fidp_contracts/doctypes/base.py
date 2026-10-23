# FILE: packages/contracts/src/fidp_contracts/doctypes/base.py
"""Document-type plugin base registry contracts (formerly document_types.py)."""

from enum import StrEnum
from typing import Any, Literal

from ..common import Contract, JsonPointer


class DocumentType(StrEnum):
    BANK_STATEMENT = "bank_statement"
    INVOICE = "invoice"
    # future: PURCHASE_ORDER = "purchase_order", RECEIPT = "receipt", ...


DocumentTypeChoice = DocumentType | Literal["auto"]


class EntityArray(Contract):
    """A repeating entity (transactions, line items) the aligner maps to table rows."""

    pointer: JsonPointer  # "/transactions"
    item_label: str  # "Transaction"
    layout_structure: Literal["table_rows", "key_value_block", "free_text"] = "table_rows"
    key_fields: list[str] = []  # fields used for sequence alignment


class ValidationRuleDescriptor(Contract):
    id: str  # e.g. "balance_chain"
    title: str
    description: str = ""
    default_severity: Literal["error", "warning", "info"] = "error"


class DocumentTypeDescriptor(Contract):
    """Served to the frontend so the editor/review UI never hard-codes a document type."""

    type: DocumentType
    label: str
    schema_version: str
    json_schema: dict[str, Any]
    entity_arrays: list[EntityArray] = []
    field_labels: dict[str, str] = {}  # pointer pattern -> human label
    validation_rules: list[ValidationRuleDescriptor] = []
    pipeline_id: str
    ui_hints: dict[str, Any] = {}
