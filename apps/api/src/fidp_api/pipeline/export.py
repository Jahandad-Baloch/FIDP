# apps/api/src/fidp_api/pipeline/export.py
"""Multi-sheet tabular export generation (JSON, CSV, XLSX) for FIDP documents."""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import zipfile
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.doctypes.export import (
    ExportColumnMapping,
    ExportFormat,
    ExportProfile,
    ExportSheet,
)
from fidp_contracts.results import ExtractionResult
from fidp_core.doctypes.exports import DEFAULT_EXPORT_MAPPINGS
from fidp_core.pointers import get_ptr

_CLEAN_KEYS = (
    "document_id",
    "document_type",
    "schema_version",
    "version",
    "document_info",
    "extraction",
)

_INTERNAL_ENVELOPE_KEYS = frozenset(
    {
        "result_id",
        "run_id",
        "parent_version",
        "created_at",
        "created_by",
        "field_meta",
        "node_ids",
        "corrections",
        "approval",
        "validation",
        "provenance",
    }
)

# Standard library feature check (Pylance safe, no try/except binding ambiguity)
HAS_OPENPYXL: bool = importlib.util.find_spec("openpyxl") is not None


def _format_cell_value(value: Any, col_format: str) -> Any:
    if value is None:
        return ""
    if col_format == "date":
        if isinstance(value, datetime):
            return value.date().isoformat()
        if isinstance(value, date):
            return value.isoformat()
        return str(value)
    if col_format == "amount":
        if isinstance(value, Decimal | float | int):
            return float(value)
        try:
            return float(Decimal(str(value).replace("$", "").replace(",", "").strip()))
        except Exception:
            return str(value)
    return str(value)


def extract_sheet_rows(
    data: dict[str, Any], sheet: ExportSheet
) -> tuple[list[str], list[list[Any]]]:
    """Extract headers and formatted data rows from extraction dict."""
    headers = [col.header for col in sheet.columns]
    rows: list[list[Any]] = []

    if sheet.array_pointer is None:
        # Scalar summary row
        row_values = [
            _format_cell_value(get_ptr(data, col.pointer), col.format) for col in sheet.columns
        ]
        rows.append(row_values)
    else:
        # Repeating array items (line_items, transactions)
        items = get_ptr(data, sheet.array_pointer) or []
        for item in items:
            row_values = []
            for col in sheet.columns:
                val = get_ptr(item, col.pointer)
                row_values.append(_format_cell_value(val, col.format))
            rows.append(row_values)

    return headers, rows


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        # Preserve exact monetary precision consistent with BankStatementExtraction/InvoiceExtraction
        return str(obj)
    if isinstance(obj, datetime | date):
        return obj.isoformat()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def generate_json_export(
    result: ExtractionResult[Any, Any] | dict[str, Any],
    profile: ExportProfile = ExportProfile.CLEAN,
    include_provenance: bool = False,
) -> bytes:
    """Serialize extraction result to JSON using either CLEAN (ERP) or AUDIT (compliance) profile."""
    res_dict = (
        result.model_dump(mode="json") if isinstance(result, ExtractionResult) else dict(result)
    )

    if profile == ExportProfile.CLEAN:
        payload = {k: res_dict[k] for k in _CLEAN_KEYS if k in res_dict}
        # Guarantee zero internal metadata keys leak into clean ERP payloads
        for k in _INTERNAL_ENVELOPE_KEYS:
            payload.pop(k, None)
        return json.dumps(payload, indent=2, ensure_ascii=False, default=_json_default).encode(
            "utf-8"
        )

    # ExportProfile.AUDIT: full ExtractionResult envelope; strip provenance unless requested
    if not include_provenance and "provenance" in res_dict:
        res_dict = {k: v for k, v in res_dict.items() if k != "provenance"}

    return json.dumps(res_dict, indent=2, ensure_ascii=False, default=_json_default).encode("utf-8")


def generate_csv_export(data: dict[str, Any], mapping: ExportColumnMapping) -> bytes:
    """Generate CSV text bytes. Multi-sheet mappings delimit sheets with section headers."""
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")

    for i, sheet in enumerate(mapping.sheets):
        if i > 0:
            writer.writerow([])
            writer.writerow([f"--- Sheet: {sheet.name} ---"])

        headers, rows = extract_sheet_rows(data, sheet)
        writer.writerow(headers)
        for r in rows:
            writer.writerow(r)

    return output.getvalue().encode("utf-8")


def _generate_xlsx_openpyxl(data: dict[str, Any], mapping: ExportColumnMapping) -> bytes:
    # Unconditional scoped imports: Pylance guarantees these symbols are 100% bound
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    default_sheet = wb.active

    for i, sheet_def in enumerate(mapping.sheets):
        ws = (
            default_sheet
            if i == 0 and default_sheet is not None
            else wb.create_sheet(title=sheet_def.name)
        )
        ws.title = sheet_def.name

        headers, rows = extract_sheet_rows(data, sheet_def)
        ws.append(headers)

        header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")

        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="left", vertical="center")

        for r_idx, row in enumerate(rows, start=2):
            ws.append(row)
            for c_idx, col_def in enumerate(sheet_def.columns, start=1):
                cell = ws.cell(row=r_idx, column=c_idx)
                if col_def.format == "amount" and isinstance(cell.value, int | float):
                    cell.number_format = "#,##0.00"
                    cell.alignment = Alignment(horizontal="right")
                elif col_def.format == "date":
                    cell.alignment = Alignment(horizontal="center")

        for col in ws.columns:
            col_cells = list(col)
            if not col_cells:
                continue
            first_cell = col_cells[0]
            if not isinstance(first_cell.column, int):
                continue
            max_len = max(len(str(c.value or "")) for c in col_cells)
            col_letter = get_column_letter(first_cell.column)
            ws.column_dimensions[col_letter].width = max(max_len + 4, 12)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _generate_xlsx_minimal(data: dict[str, Any], mapping: ExportColumnMapping) -> bytes:
    """Minimal OpenXML spreadsheet generator fallback when openpyxl is not installed."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        # [Content_Types].xml
        sheet_overrides = "".join(
            f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(len(mapping.sheets))
        )
        z.writestr(
            "[Content_Types].xml",
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            f'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            f'<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            f"{sheet_overrides}"
            f"</Types>",
        )

        # _rels/.rels
        z.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )

        # xl/_rels/workbook.xml.rels
        wb_rels = "".join(
            f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>'
            for i in range(len(mapping.sheets))
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{wb_rels}</Relationships>",
        )

        # xl/workbook.xml
        sheets_xml = "".join(
            f'<sheet name="{s.name}" sheetId="{i + 1}" r:id="rId{i + 1}"/>'
            for i, s in enumerate(mapping.sheets)
        )
        z.writestr(
            "xl/workbook.xml",
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f"<sheets>{sheets_xml}</sheets></workbook>",
        )

        # xl/worksheets/sheet{i+1}.xml
        for i, sheet_def in enumerate(mapping.sheets):
            headers, rows = extract_sheet_rows(data, sheet_def)
            sheet_rows_xml = []

            # Header row
            h_cells = "".join(
                f'<c r="{chr(65 + c_idx)}1" t="inlineStr"><is><t>{h}</t></is></c>'
                for c_idx, h in enumerate(headers)
            )
            sheet_rows_xml.append(f'<row r="1">{h_cells}</row>')

            for r_idx, row in enumerate(rows, start=2):
                cells_xml = []
                for c_idx, val in enumerate(row):
                    col_let = chr(65 + c_idx)
                    if isinstance(val, int | float):
                        cells_xml.append(f'<c r="{col_let}{r_idx}"><v>{val}</v></c>')
                    else:
                        cells_xml.append(
                            f'<c r="{col_let}{r_idx}" t="inlineStr"><is><t>{val!s}</t></is></c>'
                        )
                sheet_rows_xml.append(f'<row r="{r_idx}">{"".join(cells_xml)}</row>')

            z.writestr(
                f"xl/worksheets/sheet{i + 1}.xml",
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f"<sheetData>{''.join(sheet_rows_xml)}</sheetData></worksheet>",
            )

    return buf.getvalue()


def generate_xlsx_export(data: dict[str, Any], mapping: ExportColumnMapping) -> bytes:
    """Generate binary Excel XLSX workbook bytes."""
    if HAS_OPENPYXL:
        return _generate_xlsx_openpyxl(data, mapping)
    return _generate_xlsx_minimal(data, mapping)


def export_document_result(
    result: ExtractionResult[Any, Any] | dict[str, Any],
    doc_type: DocumentType,
    fmt: ExportFormat,
    mapping: ExportColumnMapping | None = None,
    include_provenance: bool = False,
    profile: ExportProfile = ExportProfile.CLEAN,
) -> tuple[bytes, str, str]:
    """Execute complete export pipeline.

    Returns:
        (content_bytes, mime_type, file_extension)
    """
    effective_mapping = mapping or DEFAULT_EXPORT_MAPPINGS.get(doc_type)

    if fmt == ExportFormat.JSON:
        return (
            generate_json_export(result, profile=profile, include_provenance=include_provenance),
            "application/json",
            "json",
        )

    if effective_mapping is None:
        raise ValueError(f"No export column mapping defined for document type: {doc_type}")

    ext_data = (
        result.extraction.model_dump(mode="json")
        if isinstance(result, ExtractionResult)
        else (result.get("extraction") or result)
    )

    if fmt == ExportFormat.CSV:
        return (
            generate_csv_export(ext_data, effective_mapping),
            "text/csv; charset=utf-8",
            "csv",
        )

    if fmt == ExportFormat.XLSX:
        return (
            generate_xlsx_export(ext_data, effective_mapping),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "xlsx",
        )

    raise ValueError(f"Unsupported export format: {fmt}")
