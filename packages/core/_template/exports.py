# packages/core/src/fidp_core/doctypes/_template/exports.py
"""Template: Default tabular export column mappings (CSV / XLSX)."""

from fidp_contracts.doctypes.export import ExportColumn, ExportColumnMapping, ExportSheet

_c = ExportColumn

TEMPLATE_EXPORT_MAPPING = ExportColumnMapping(
    sheets=[
        ExportSheet(
            name="Summary",
            columns=[
                _c(header="Party Name", pointer="/party_name"),
                _c(header="Document ID", pointer="/document_number"),
                _c(header="Issue Date", pointer="/issue_date", format="date"),
                _c(header="Currency", pointer="/currency"),
                _c(header="Subtotal", pointer="/subtotal", format="amount"),
                _c(header="Tax", pointer="/tax_total", format="amount"),
                _c(header="Total Amount", pointer="/total_amount", format="amount"),
            ],
        ),
        ExportSheet(
            name="Items",
            array_pointer="/items",
            columns=[
                _c(header="Description", pointer="/description"),
                _c(header="Quantity", pointer="/quantity", format="amount"),
                _c(header="Unit Price", pointer="/unit_price", format="amount"),
                _c(header="Amount", pointer="/amount", format="amount"),
            ],
        ),
    ]
)
