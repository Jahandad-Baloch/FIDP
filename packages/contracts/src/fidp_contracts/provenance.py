# FILE: packages/contracts/src/fidp_contracts/provenance.py
"""Provenance: JSON pointer -> PDF words/rects. Stored beside, never inside, the extraction."""

from enum import StrEnum
from typing import Literal

from pydantic import model_validator

from .common import Confidence, Contract, JsonPointer, NodeId, Rect


class LinkStatus(StrEnum):
    EXACT = "exact"
    FUZZY = "fuzzy"
    AMBIGUOUS = "ambiguous"
    DERIVED = "derived"  # not literally in the PDF (computed, enum)
    UNLINKED = "unlinked"
    MANUAL = "manual"  # human-made; never overwritten by re-alignment


class Span(Contract):
    page: int
    word_ids: list[str]
    rects: list[Rect]  # one per physical line (wraps)


class Candidate(Contract):
    spans: list[Span]
    score: float | None = None


class Link(Contract):
    node_id: NodeId
    status: LinkStatus
    confidence: Confidence | None = None
    method: Literal["aligner", "llm_evidence", "manual", "derived"] = "aligner"
    spans: list[Span] = []
    candidates: list[Candidate] = []  # populated when status == ambiguous
    evidence_line_ids: list[str] = []
    anchor_id: str | None = None  # layout row / key-value the link was resolved against
    note: str | None = None  # why the link is fuzzy / ambiguous / paired by order

    @model_validator(mode="after")
    def _status_rules(self) -> "Link":
        if self.status == LinkStatus.UNLINKED and self.spans:
            raise ValueError("unlinked link must not carry spans")
        if (
            self.status in (LinkStatus.EXACT, LinkStatus.FUZZY, LinkStatus.MANUAL)
            and not self.spans
        ):
            raise ValueError(f"{self.status} link requires at least one span")
        if self.status == LinkStatus.AMBIGUOUS and len(self.candidates) < 2:
            raise ValueError("ambiguous link requires >=2 candidates")
        return self


class ProvenanceStats(Contract):
    total: int = 0
    by_status: dict[str, int] = {}


class ProvenanceMap(Contract):
    links: dict[JsonPointer, Link] = {}
    stats: ProvenanceStats = ProvenanceStats()
    layout_artifact_id: str | None = None  # which LayoutIndex these spans refer to

    def recompute_stats(self) -> "ProvenanceMap":
        by: dict[str, int] = {}
        for link in self.links.values():
            by[link.status.value] = by.get(link.status.value, 0) + 1
        self.stats = ProvenanceStats(total=len(self.links), by_status=by)
        return self
