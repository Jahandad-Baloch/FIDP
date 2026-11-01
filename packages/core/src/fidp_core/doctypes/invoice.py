# packages/core/src/fidp_core/doctypes/invoice.py
"""Invoice plugin: what to align, how to label fields, which checks apply."""

from fidp_contracts.alignment import (
    ArrayBinding,
    FieldBinding,
    GeometryRules,
    LayoutProfile,
    ScalarBinding,
)
from fidp_contracts.doctypes.base import DocumentType, EntityArray, ValidationRuleDescriptor
from fidp_contracts.doctypes.invoice import InvoiceExtraction
from fidp_contracts.results import DocumentInfo

SCHEMA_VERSION = "1.0"
PIPELINE_ID = "invoice.default"

INVOICE_PROFILE = LayoutProfile(
    document_type=DocumentType.INVOICE,
    geometry=GeometryRules(
        table_header_keywords=[
            "description",
            "quantity",
            "qty",
            "unit price",
            "price",
            "rate",
            "amount",
            "total",
            "item",
        ],
        table_end_patterns=[
            r"sub\s*total",
            r"total\s*(?:due|amount)?",
            r"tax\b",
            r"payment\s*terms",
            r"thank\s*you",
        ],
        seg_gap_factor=1.6,
        col_cluster_gap=15.0,
    ),
    arrays=[
        ArrayBinding(
            pointer="/line_items",
            table_kind="line_items",
            row_kinds=["line_item"],
            fields={
                "description": FieldBinding(role="desc", type="text", weight=1.0),
                "quantity": FieldBinding(role="qty", type="amount", weight=0.8),
                "unit_price": FieldBinding(role="unit_price", type="amount", weight=0.8),
                "amount": FieldBinding(role="amount", type="amount", weight=1.2),
            },
        )
    ],
    scalars=[
        ScalarBinding(
            pointer="/vendor_name",
            type="text",
            label_patterns=[r"^from", r"^vendor", r"^seller", r"company name"],
            repeat_policy="first",
            avoid_table=True,
        ),
        ScalarBinding(
            pointer="/invoice_number",
            type="id",
            label_patterns=[
                r"invoice (?:no|number|num|#)",
                r"^inv\s*#?",
                r"^invoice$",
                r"bill\s*number",
            ],
            repeat_policy="first",
            avoid_table=True,
        ),
        ScalarBinding(
            pointer="/invoice_date",
            type="date",
            label_patterns=[r"invoice date", r"^date\b", r"bill date", r"issue date"],
            repeat_policy="first",
            avoid_table=True,
        ),
        ScalarBinding(
            pointer="/due_date",
            type="date",
            label_patterns=[r"due date", r"payment due", r"pay by", r"expiry date"],
            repeat_policy="first",
            avoid_table=True,
        ),
        ScalarBinding(pointer="/currency", type="text", derived=True),
        ScalarBinding(
            pointer="/subtotal",
            type="amount",
            label_patterns=[r"sub\s*total", r"net\s*amount", r"total\s*before\s*tax"],
            avoid_table=True,
        ),
        ScalarBinding(
            pointer="/tax_total",
            type="amount",
            label_patterns=[
                r"\btax\b",
                r"\bgst\b",
                r"\bhst\b",
                r"\bpst\b",
                r"\bvat\b",
                r"sales tax",
            ],
            avoid_table=True,
        ),
        ScalarBinding(
            pointer="/total",
            type="amount",
            label_patterns=[
                r"^total",
                r"amount due",
                r"balance due",
                r"grand total",
                r"total payable",
            ],
            avoid_table=True,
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
    "/vendor_name": "Vendor name",
    "/invoice_number": "Invoice number",
    "/invoice_date": "Invoice date",
    "/due_date": "Due date",
    "/currency": "Currency",
    "/subtotal": "Subtotal",
    "/tax_total": "Tax total",
    "/total": "Total due",
    "/line_items/*/description": "Line item description",
    "/line_items/*/quantity": "Quantity",
    "/line_items/*/unit_price": "Unit price",
    "/line_items/*/amount": "Amount",
}

VALIDATION_RULES = [
    ValidationRuleDescriptor(
        id="invoice_totals",
        title="Invoice totals reconciliation",
        description="Line items sum to subtotal; subtotal plus tax equals total.",
        default_severity="error",
    ),
    ValidationRuleDescriptor(
        id="line_item_math",
        title="Line item math verification",
        description="Line item amount matches quantity multiplied by unit price.",
        default_severity="warning",
    ),
    ValidationRuleDescriptor(
        id="invoice_dates",
        title="Invoice chronology",
        description="Due date is on or after the invoice date.",
        default_severity="warning",
    ),
]


def build_document_info(x: InvoiceExtraction, page_count: int | None = None) -> DocumentInfo:
    """Derive DocumentInfo from an InvoiceExtraction."""
    ids: dict[str, str] = {}
    if x.invoice_number:
        ids["invoice_number"] = x.invoice_number
    return DocumentInfo(
        page_count=page_count,
        issuer=x.vendor_name,
        currency=x.currency,
        document_date=x.invoice_date,
        identifiers=ids,
    )
