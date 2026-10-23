# FILE: packages/contracts/src/fidp_contracts/layout.py
"""Generalized layout index (artifact produced by the geometry node, served per page)."""

from enum import StrEnum
from typing import Any, Literal

from .common import Contract, Rect


class WordRegion(StrEnum):
    OTHER = "other"
    FURNITURE = "furniture"
    TABLE_HEADER = "table_header"
    TABLE = "table"
    LABEL = "label"
    VALUE = "value"


class LayoutPage(Contract):
    page: int
    width: float
    height: float
    rotation: int = 0
    mediabox: Rect
    cropbox: Rect


class LayoutWord(Contract):
    id: str
    page: int
    text: str
    norm: str
    bbox: Rect
    size: float
    line: str
    seg: str
    region: WordRegion = WordRegion.OTHER
    role: str | None = None  # date | desc | withdrawn | ... | label | value
    ref: str | None = None  # owning table row / key-value id


class LayoutLine(Contract):
    id: str
    page: int
    idx: int
    bbox: Rect
    text: str
    word_ids: list[str]
    seg_ids: list[str]
    region: WordRegion = WordRegion.OTHER


class LayoutSegment(Contract):
    """Sub-span of a line split at wide gaps (separates side-by-side blocks)."""

    id: str
    line: str
    text: str
    word_ids: list[str]
    bbox: Rect


class TableColumn(Contract):
    role: str
    label: str | None = None
    x_anchor: float | None = None
    align: Literal["left", "right"] = "left"


class TableCell(Contract):
    text: str
    word_ids: list[str]
    rects: list[Rect]  # one per physical line the cell spans


class TableRow(Contract):
    id: str
    page: int
    kind: str  # txn | opening_balance | closing_balance | line_item ...
    line_ids: list[str]
    bbox: Rect
    band: Rect  # full-width band for row highlight / hit-test
    cells: dict[str, TableCell] = {}
    values: dict[str, str] = {}  # normalized decimals / dates as strings
    checks: dict[str, bool] = {}
    warnings: list[str] = []


class Table(Contract):
    id: str
    kind: str  # "transactions" | "line_items" ...
    pages: list[int]
    columns: list[TableColumn]
    rows: list[TableRow]


class KeyValue(Contract):
    id: str
    page: int
    label: str
    label_norm: str
    value: str
    label_word_ids: list[str]
    value_word_ids: list[str]
    rects: list[Rect]


class LayoutIndex(Contract):
    version: int = 1
    pages: list[LayoutPage]
    words: list[LayoutWord]
    lines: list[LayoutLine]
    segments: list[LayoutSegment]
    tables: list[Table] = []
    key_values: list[KeyValue] = []
    checks: dict[str, Any] = {}
    params: dict[str, Any] = {}
