"""Alignment-side contracts: profile (what to align), config (how), candidates, report, requests."""

from typing import Any, Literal

from pydantic import Field

from .common import Contract, JsonPointer
from .doctypes import DocumentType
from .provenance import Link, Span

FieldType = Literal["date", "amount", "text", "id"]


# ---- how to align ---------------------------------------------------------------------------
class ScoreWeights(Contract):
    by_type: dict[str, float] = {"date": 0.8, "text": 0.8, "amount": 1.0, "id": 1.0}
    by_role: dict[str, float] = {"balance": 1.5}  # running balances are near-unique anchors
    evidence_boost: float = 0.05  # prior from LLM-provided evidence line ids

    def weight(self, role: str, ftype: str, override: float | None = None) -> float:
        if override is not None:
            return override
        return self.by_role.get(role, self.by_type.get(ftype, 1.0))


class AmountFormatRules(Contract):
    decimal_comma: bool = False  # 1.234,50
    ignore_sign: bool = True  # statements print magnitudes; sign is implied by column
    currency_symbols: list[str] = ["$", "€", "£", "CAD", "USD"]


class DateFormatRules(Contract):
    day_first: bool = False  # 05/03 means 5 March when True
    infer_missing_year: bool = True  # row dates like "Apr 24" carry no year


class AlignerConfig(Contract):
    weights: ScoreWeights = ScoreWeights()
    amount: AmountFormatRules = AmountFormatRules()
    date: DateFormatRules = DateFormatRules()
    min_row_score: float = Field(
        default=0.55, ge=0, le=1
    )  # below this a JSON item and a row are not paired
    out_of_order_min: float = Field(
        0.8, ge=0, le=1
    )  # second pass for items the monotone DP skipped
    exact_text: float = Field(default=0.97, ge=0, le=1)
    scalar_min: float = Field(default=0.7, ge=0, le=1)
    ambiguity_margin: float = Field(default=0.05, ge=0, le=1)
    twin_confidence_cap: float = Field(
        default=0.9, ge=0, le=1
    )  # identical rows are paired by order only
    max_ambiguous_candidates: int = 4


# ---- what to align (per document type) -----------------------------------------------------
class GeometryRules(Contract):
    """Declarative rules for the geometry node.
    (geometry_index.py still hard-codes the bank-statement values;
    moving it onto this model is part of the geometry refactor.)"""

    table_header_keywords: list[str] = []
    row_start_pattern: str = ""
    table_end_patterns: list[str] = []
    footer_patterns: list[str] = []
    seg_gap_factor: float = 1.6
    col_cluster_gap: float = 15.0


class FieldBinding(Contract):
    role: str  # table column role (date, desc, withdrawn, ...)
    type: FieldType
    weight: float | None = None


class ArrayBinding(Contract):
    pointer: JsonPointer  # "/transactions"
    table_kind: str  # layout Table.kind
    row_kinds: list[str]  # which TableRow.kind are items (excludes opening/closing)
    fields: dict[str, FieldBinding]  # JSON field name -> column role


class ScalarBinding(Contract):
    pointer: JsonPointer
    type: FieldType
    label_patterns: list[str] = []  # regexes on normalized label text
    repeat_policy: Literal["first", "ambiguous"] = "first"
    allow_partial: bool = False  # accept dates without a year
    avoid_table: bool = True
    derived: bool = False  # not in the PDF (e.g. currency); linked as `derived`


class LayoutProfile(Contract):
    document_type: DocumentType
    geometry: GeometryRules = GeometryRules()
    arrays: list[ArrayBinding] = []
    scalars: list[ScalarBinding] = []


# ---- candidates / report --------------------------------------------------------------------
class AlignmentCandidate(Contract):
    pointer: JsonPointer
    spans: list[Span]
    score: float
    components: dict[str, float] = {}
    origin: str = "scan"  # kv | scan | kv_mismatch | row


class FieldTypeStats(Contract):
    total: int = 0
    linked: int = 0
    exact: int = 0
    fuzzy: int = 0
    ambiguous: int = 0
    derived: int = 0
    unlinked: int = 0


class AlignmentReport(Contract):
    total_nodes: int = 0
    coverage: float = 0.0  # (exact+fuzzy+manual+derived) / total
    by_status: dict[str, int] = {}
    by_field_type: dict[str, FieldTypeStats] = {}
    json_items: int = 0
    rows_matched: int = 0
    unmatched_items: list[JsonPointer] = []  # JSON items with no PDF row (hallucination signal)
    missing_rows: list[str] = []  # PDF rows with no JSON item (omission signal)
    untracked_pointers: list[JsonPointer] = []  # non-null leaves no binding covers
    timings_ms: dict[str, float] = {}


# ---- requests -------------------------------------------------------------------------------
class RealignRequest(Contract):
    pointer: JsonPointer
    value: Any
    prev_link: Link | None = None  # search near it first


class RealignResponse(Contract):
    pointer: JsonPointer
    link: Link
    scope: Literal["row", "page", "document", "none"]
    candidates_considered: int = 0


class ManualLinkRequest(Contract):
    pointer: JsonPointer
    word_ids: list[str] = Field(min_length=1)
    page: int | None = None
