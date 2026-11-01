# packages/core/src/fidp_core/doctypes/_template/descriptor.py
"""Template: Frontend UI hints, localized labels, and entity array descriptors."""

from fidp_contracts.doctypes.base import EntityArray, ValidationRuleDescriptor

SCHEMA_VERSION = "1.0"
PIPELINE_ID = "custom_document.default"

ENTITY_ARRAYS = [
    EntityArray(
        pointer="/items",
        item_label="Item",
        layout_structure="table_rows",
        key_fields=["description", "quantity", "amount"],
    )
]

FIELD_LABELS = {
    "/party_name": "Party / Issuer",
    "/document_number": "Document Number",
    "/issue_date": "Issue Date",
    "/currency": "Currency",
    "/subtotal": "Subtotal",
    "/tax_total": "Tax Total",
    "/total_amount": "Total Amount",
    "/items/*/description": "Item Description",
    "/items/*/quantity": "Quantity",
    "/items/*/unit_price": "Unit Price",
    "/items/*/amount": "Amount",
}

VALIDATION_RULES = [
    ValidationRuleDescriptor(
        id="totals_reconciliation",
        title="Totals Reconciliation",
        description="Line items sum to subtotal; subtotal plus tax equals total amount.",
        default_severity="error",
    ),
    ValidationRuleDescriptor(
        id="item_math",
        title="Line Item Calculations",
        description="Item amount equals quantity multiplied by unit price.",
        default_severity="warning",
    ),
]
