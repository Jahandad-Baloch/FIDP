# FILE: packages/core/src/fidp_core/doctypes/exports.py
"""Default export column mappings per document type (moved from fidp_contracts.doctypes.export)."""

from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.doctypes.export import ExportColumn, ExportColumnMapping, ExportSheet

_c = ExportColumn

DEFAULT_EXPORT_MAPPINGS: dict[DocumentType, ExportColumnMapping] = {
    DocumentType.BANK_STATEMENT: ExportColumnMapping(
        sheets=[
            ExportSheet(
                name="Summary",
                columns=[
                    _c(header="Institution", pointer="/institution"),
                    _c(header="Account holder", pointer="/account_holder"),
                    _c(header="Account", pointer="/account_number_masked"),
                    _c(header="Account type", pointer="/account_type"),
                    _c(header="Currency", pointer="/currency"),
                    _c(header="Period start", pointer="/period_start", format="date"),
                    _c(header="Period end", pointer="/period_end", format="date"),
                    _c(header="Opening balance", pointer="/opening_balance", format="amount"),
                    _c(header="Closing balance", pointer="/closing_balance", format="amount"),
                    _c(header="Total withdrawals", pointer="/total_withdrawals", format="amount"),
                    _c(header="Total deposits", pointer="/total_deposits", format="amount"),
                ],
            ),
            ExportSheet(
                name="Transactions",
                array_pointer="/transactions",
                columns=[
                    _c(header="Date", pointer="/date", format="date"),
                    _c(header="Description", pointer="/description"),
                    _c(header="Withdrawal", pointer="/withdrawal", format="amount"),
                    _c(header="Deposit", pointer="/deposit", format="amount"),
                    _c(header="Balance", pointer="/balance", format="amount"),
                ],
            ),
        ]
    ),
    DocumentType.INVOICE: ExportColumnMapping(
        sheets=[
            ExportSheet(
                name="Summary",
                columns=[
                    _c(header="Vendor", pointer="/vendor_name"),
                    _c(header="Invoice number", pointer="/invoice_number"),
                    _c(header="Invoice date", pointer="/invoice_date", format="date"),
                    _c(header="Due date", pointer="/due_date", format="date"),
                    _c(header="Currency", pointer="/currency"),
                    _c(header="Subtotal", pointer="/subtotal", format="amount"),
                    _c(header="Tax", pointer="/tax_total", format="amount"),
                    _c(header="Total", pointer="/total", format="amount"),
                ],
            ),
            ExportSheet(
                name="Line items",
                array_pointer="/line_items",
                columns=[
                    _c(header="Description", pointer="/description"),
                    _c(header="Quantity", pointer="/quantity", format="amount"),
                    _c(header="Unit price", pointer="/unit_price", format="amount"),
                    _c(header="Amount", pointer="/amount", format="amount"),
                ],
            ),
        ]
    ),
}
