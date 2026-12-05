# FILE: packages/contracts/src/fidp_contracts/doctypes/export.py
"""Export contracts: what a reviewer downloads (JSON / CSV / XLSX) and how columns are mapped."""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import model_validator

from ..common import ApiError, Contract, JsonPointer


class ExportFormat(StrEnum):
    JSON = "json"
    CSV = "csv"
    XLSX = "xlsx"


class ExportStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class ExportProfile(StrEnum):
    CLEAN = "clean"
    AUDIT = "audit"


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
    def _columns_ok(self) -> "ExportSheet":
        if not self.columns:
            raise ValueError("a sheet needs at least one column")
        headers = [c.header for c in self.columns]
        if len(headers) != len(set(headers)):
            raise ValueError(f"duplicate column headers in sheet {self.name!r}")
        return self


class ExportColumnMapping(Contract):
    sheets: list[ExportSheet]

    @model_validator(mode="after")
    def _sheets_ok(self) -> "ExportColumnMapping":
        names = [s.name for s in self.sheets]
        if not names or len(names) != len(set(names)):
            raise ValueError("mapping needs at least one sheet and sheet names must be unique")
        return self


class ExportRequest(Contract):
    document_id: str
    format: ExportFormat
    profile: ExportProfile = ExportProfile.CLEAN
    result_version: int | None = None  # None = current result
    mapping: ExportColumnMapping | None = None  # None = the document type's default mapping
    include_provenance: bool = False  # JSON audit profile only: embed page/rect links per field

    @model_validator(mode="after")
    def _validate_profile_flags(self) -> "ExportRequest":
        if self.include_provenance and self.format != ExportFormat.JSON:
            raise ValueError("include_provenance is only valid for JSON exports")
        return self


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
