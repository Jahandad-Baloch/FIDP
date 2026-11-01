# FILE: packages/contracts/src/fidp_contracts/evaluation.py
"""Evaluation-harness contracts: synthetic documents, ground truth, metrics, runs."""

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from .alignment import AlignerConfig, AlignmentReport
from .common import Contract, JsonPointer, Rect
from .doctypes.base import DocumentType
from .settings import LlmSelection


class SyntheticDocSpec(Contract):
    spec_id: str
    document_type: DocumentType
    seed: int
    n_rows: int = Field(default=20, ge=1, le=2000)
    layout_variant: str = "scotia_like"  # named generator layout
    locale: Literal["en_CA", "fr_CA", "de_DE"] = "en_CA"
    duplicate_amount_rate: float = Field(
        default=0.2, ge=0.0, le=1.0
    )  # how often amounts repeat (the hard case)
    wrap_rate: float = Field(
        default=0.5, ge=0.0, le=1.0
    )  # share of descriptions wrapping to a 2nd line


class GroundTruthLink(Contract):
    pointer: JsonPointer
    page: int
    rects: list[Rect]


class GroundTruth(Contract):
    expected_extraction: dict[str, Any]
    links: list[GroundTruthLink]


class EvalCase(Contract):
    case_id: str
    spec: SyntheticDocSpec
    pdf_path: str
    truth: GroundTruth


class EvalDataset(Contract):
    dataset_id: str
    name: str
    document_type: DocumentType
    version: str
    created_at: datetime
    cases: list[EvalCase]


class FieldScore(Contract):
    total: int = 0  # ground-truth links of this field type
    linked: int = 0  # aligner produced a usable link
    correct: int = 0  # link overlaps ground truth (IoU >= threshold)
    precision: float = Field(default=0.0, ge=0.0, le=1.0)  # correct / linked
    recall: float = Field(default=0.0, ge=0.0, le=1.0)  # correct / total


class EvalFailure(Contract):
    pointer: JsonPointer
    kind: Literal["wrong_link", "missed_link", "wrong_value", "spurious_link"]
    iou: float | None = Field(default=None, ge=0.0, le=1.0)
    detail: str | None = None


class EvalMetrics(Contract):
    link_precision: float = Field(default=0.0, ge=0.0, le=1.0)
    link_recall: float = Field(default=0.0, ge=0.0, le=1.0)
    coverage: float = Field(default=0.0, ge=0.0, le=1.0)
    extraction_accuracy: float | None = Field(
        default=None, ge=0.0, le=1.0
    )  # None when the oracle extraction was used
    mean_iou: float = Field(default=0.0, ge=0.0, le=1.0)
    row_match_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    by_field_type: dict[str, FieldScore] = {}


class EvalCaseResult(Contract):
    case_id: str
    metrics: EvalMetrics
    report: AlignmentReport | None = None
    failures: list[EvalFailure] = []


class EvalRun(Contract):
    run_id: str
    dataset_id: str
    started_at: datetime
    finished_at: datetime | None = None
    git_sha: str | None = None
    aligner: AlignerConfig = AlignerConfig()
    llm: LlmSelection | None = None  # None = ground-truth extraction fed to the aligner
    iou_threshold: float = Field(default=0.5, gt=0.0, le=1.0)
    aggregate: EvalMetrics
    cases: list[EvalCaseResult] = []


class EvalReport(Contract):
    eval_id: str
    summary_markdown: str
    metrics: EvalMetrics
