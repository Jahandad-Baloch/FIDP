# FILE: packages/core/src/fidp_core/doctypes/invoice.py
"""Invoice plugin: what to align, how to label fields, which checks apply.

The geometry node does not build invoice line-item tables yet, so the array binding links
nothing until it does; scalar fields align against the label/value blocks as usual.
"""

from fidp_contracts.alignment import (
    ArrayBinding,
    FieldBinding,
    GeometryRules,
    LayoutProfile,
    ScalarBinding,
)
from fidp_contracts.doctypes.base import DocumentType, EntityArray, ValidationRuleDescriptor

SCHEMA_VERSION = "1.0"
PIPELINE_ID = "invoice.default"

INVOICE_PROFILE = LayoutProfile(
    document_type=DocumentType.INVOICE,
    geometry=GeometryRules(),
    arrays=[
        ArrayBinding(
            pointer="/line_items",
            table_kind="line_items",
            row_kinds=["line_item"],
            fields={
                "description": FieldBinding(role="desc", type="text"),
                "quantity": FieldBinding(role="qty", type="amount"),
                "unit_price": FieldBinding(role="unit_price", type="amount"),
                "amount": FieldBinding(role="amount", type="amount"),
            },
        )
    ],
    scalars=[
        ScalarBinding(pointer="/vendor_name", type="text"),
        ScalarBinding(
            pointer="/invoice_number",
            type="id",
            label_patterns=[r"invoice (?:no|number|num|#)", r"^invoice$"],
        ),
        ScalarBinding(
            pointer="/invoice_date", type="date", label_patterns=[r"invoice date", r"^date"]
        ),
        ScalarBinding(
            pointer="/due_date", type="date", label_patterns=[r"due date", r"payment due"]
        ),
        ScalarBinding(pointer="/currency", type="text", derived=True),
        ScalarBinding(pointer="/subtotal", type="amount", label_patterns=[r"sub ?total"]),
        ScalarBinding(
            pointer="/tax_total",
            type="amount",
            label_patterns=[r"\btax\b", r"\bgst\b", r"\bhst\b", r"\bvat\b"],
        ),
        ScalarBinding(
            pointer="/total",
            type="amount",
            label_patterns=[r"^total", r"amount due", r"balance due", r"grand total"],
        ),
    ],
)

ENTITY_ARRAYS = [
    EntityArray(
        pointer="/line_items",
        item_label="Line item",
        key_fields=["description", "quantity", "amount"],
    )
]

FIELD_LABELS = {
    "/vendor_name": "Vendor",
    "/invoice_number": "Invoice number",
    "/invoice_date": "Invoice date",
    "/due_date": "Due date",
    "/currency": "Currency",
    "/subtotal": "Subtotal",
    "/tax_total": "Tax",
    "/total": "Total",
    "/line_items/*/description": "Description",
    "/line_items/*/quantity": "Quantity",
    "/line_items/*/unit_price": "Unit price",
    "/line_items/*/amount": "Amount",
}

VALIDATION_RULES = [
    ValidationRuleDescriptor(
        id="invoice_totals",
        title="Invoice totals",
        description="Line items sum to the subtotal; subtotal plus tax equals the total.",
        default_severity="error",
    ),
    ValidationRuleDescriptor(
        id="line_item_math",
        title="Line item math",
        description="Each line item amount equals quantity multiplied by unit price.",
        default_severity="warning",
    ),
    ValidationRuleDescriptor(
        id="invoice_dates",
        title="Invoice dates",
        description="Due date is on or after the invoice date.",
        default_severity="warning",
    ),
]
