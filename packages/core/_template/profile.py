# packages/core/src/fidp_core/doctypes/_template/profile.py
"""Template: Declarative LayoutProfile with ArrayBinding and ScalarBinding rules."""

from fidp_contracts.alignment import (
    ArrayBinding,
    FieldBinding,
    GeometryRules,
    LayoutProfile,
    ScalarBinding,
)
from fidp_contracts.doctypes.base import DocumentType

# Declarative profile driving the deterministic alignment engine
TEMPLATE_PROFILE = LayoutProfile(
    document_type=DocumentType.INVOICE,  # Replace with DocumentType.CUSTOM_DOCUMENT
    geometry=GeometryRules(
        table_header_keywords=[
            "item",
            "description",
            "quantity",
            "qty",
            "unit price",
            "price",
            "amount",
            "total",
        ],
        table_end_patterns=[
            r"sub\s*total",
            r"total\s*(?:amount|due)?",
            r"tax\b",
            r"thank\s*you",
        ],
        seg_gap_factor=1.6,
        col_cluster_gap=15.0,
    ),
    arrays=[
        ArrayBinding(
            pointer="/items",
            table_kind="line_items",  # Matches layout Table.kind
            row_kinds=["line_item"],  # Matches TableRow.kind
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
            pointer="/party_name",
            type="text",
            label_patterns=[r"^from", r"^vendor", r"^merchant", r"company"],
            repeat_policy="first",
            avoid_table=True,
        ),
        ScalarBinding(
            pointer="/document_number",
            type="id",
            label_patterns=[r"number", r"id", r"order\s*#?", r"reference"],
            repeat_policy="first",
            avoid_table=True,
        ),
        ScalarBinding(
            pointer="/issue_date",
            type="date",
            label_patterns=[r"date", r"issued", r"order date"],
            repeat_policy="first",
            avoid_table=True,
        ),
        ScalarBinding(pointer="/currency", type="text", derived=True),
        ScalarBinding(
            pointer="/subtotal",
            type="amount",
            label_patterns=[r"sub\s*total", r"net\s*amount"],
            avoid_table=True,
        ),
        ScalarBinding(
            pointer="/tax_total",
            type="amount",
            label_patterns=[r"\btax\b", r"\bvat\b", r"\bgst\b"],
            avoid_table=True,
        ),
        ScalarBinding(
            pointer="/total_amount",
            type="amount",
            label_patterns=[r"^total", r"grand total", r"amount due"],
            avoid_table=True,
        ),
    ],
)
