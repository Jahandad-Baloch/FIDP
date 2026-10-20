"""Export contracts: what a reviewer downloads (JSON / CSV / XLSX) and how columns are mapped."""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import model_validator

from ..common import ApiError, Contract, JsonPointer
from .base import DocumentType


class ExportFormat(StrEnum):
    JSON = "json"
    CSV = "csv"
    XLSX = "xlsx"


class ExportStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class ExportColumn(Contract):
    header: str
    pointer: (
        JsonPointer  # relative to each item for array sheets ("/date"), absolute for scalar sheets
    )
    format: Literal["text", "date", "amount"] = "text"


class ExportSheet(Contract):
    name: str
    array_pointer: JsonPointer | None = None  # None = a one-row sheet of scalar fields
    columns: list[ExportColumn]

    @model_validator(mode="after")
    def _columns_ok(self):
        if not self.columns:
            raise ValueError("a sheet needs at least one column")
        headers = [c.header for c in self.columns]
        if len(headers) != len(set(headers)):
            raise ValueError(f"duplicate column headers in sheet {self.name!r}")
        return self


class ExportColumnMapping(Contract):
    sheets: list[ExportSheet]

    @model_validator(mode="after")
    def _sheets_ok(self):
        names = [s.name for s in self.sheets]
        if not names or len(names) != len(set(names)):
            raise ValueError("mapping needs at least one sheet and sheet names must be unique")
        return self


class ExportRequest(Contract):
    document_id: str
    format: ExportFormat
    result_version: int | None = None  # None = current result
    mapping: ExportColumnMapping | None = None  # None = the document type's default mapping
    include_provenance: bool = False  # JSON only: embed page/rect links per field


class ExportRecord(Contract):
    export_id: str
    document_id: str
    result_id: str
    result_version: int
    format: ExportFormat
    status: ExportStatus = ExportStatus.QUEUED
    artifact_id: str | None = None
    requested_by: str
    created_at: datetime
    finished_at: datetime | None = None
    row_count: int | None = None
    error: ApiError | None = None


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
}
