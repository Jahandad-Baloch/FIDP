"""Review-queue computation. Mirrored in the client (TS) so threshold changes apply instantly."""

from enum import StrEnum

from fidp_contracts.common import Contract, JsonPointer
from fidp_contracts.documents import ReviewSummary
from fidp_contracts.provenance import LinkStatus
from fidp_contracts.results import CheckStatus, ExtractionResult, ReviewState
from fidp_contracts.settings import HitlPolicy


class ReviewReason(StrEnum):
    LOW_CONFIDENCE = "low_confidence"
    UNLINKED = "unlinked"
    AMBIGUOUS = "ambiguous"
    FUZZY = "fuzzy"
    FAILED_CHECK = "failed_check"
    ALWAYS_REVIEW = "always_review"


class ReviewItem(Contract):
    pointer: JsonPointer
    node_id: str | None = None
    reasons: list[ReviewReason]


def compute_review_items(result: ExtractionResult, policy: HitlPolicy) -> list[ReviewItem]:
    reasons: dict[str, set[ReviewReason]] = {}

    def add(ptr: str, why: ReviewReason):
        reasons.setdefault(ptr, set()).add(why)

    for ptr, meta in result.field_meta.items():
        if meta.review_state in (ReviewState.CONFIRMED, ReviewState.EDITED):
            continue
        if meta.confidence is not None and meta.confidence < policy.threshold_for(ptr):
            add(ptr, ReviewReason.LOW_CONFIDENCE)
        link = result.provenance.links.get(ptr)
        status = link.status if link else LinkStatus.UNLINKED
        if status == LinkStatus.UNLINKED and policy.review_unlinked:
            add(ptr, ReviewReason.UNLINKED)
        elif status == LinkStatus.AMBIGUOUS and policy.review_ambiguous:
            add(ptr, ReviewReason.AMBIGUOUS)
        elif status == LinkStatus.FUZZY and policy.review_fuzzy:
            add(ptr, ReviewReason.FUZZY)
        if policy.is_always_review(ptr):
            add(ptr, ReviewReason.ALWAYS_REVIEW)

    if policy.review_failed_checks:
        for check in result.validation.checks:
            if check.status == CheckStatus.FAILED:
                for ptr in check.pointers:
                    meta = result.field_meta.get(ptr)
                    if meta and meta.review_state in (ReviewState.CONFIRMED, ReviewState.EDITED):
                        continue
                    add(ptr, ReviewReason.FAILED_CHECK)

    return [
        ReviewItem(pointer=p, node_id=result.node_ids.get(p), reasons=sorted(r))
        for p, r in sorted(reasons.items())
    ]


def summarize(items: list[ReviewItem]) -> ReviewSummary:
    def n(reason):
        return sum(1 for i in items if reason in i.reasons)

    return ReviewSummary(
        pending=len(items),
        low_confidence=n(ReviewReason.LOW_CONFIDENCE),
        ambiguous=n(ReviewReason.AMBIGUOUS),
        unlinked=n(ReviewReason.UNLINKED),
        failed_checks=n(ReviewReason.FAILED_CHECK),
    )
