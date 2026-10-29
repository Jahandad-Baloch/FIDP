# FILE: packages/core/src/fidp_core/review.py
"""Review-queue computation. Mirrored in the client (TS) so threshold changes apply instantly."""

from fidp_contracts.documents import ReviewItem, ReviewReason, ReviewSummary
from fidp_contracts.provenance import LinkStatus
from fidp_contracts.results import CheckStatus, ExtractionResult, ReviewState
from fidp_contracts.settings import HitlPolicy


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
                    meta_check = result.field_meta.get(ptr)
                    if meta_check and meta_check.review_state in (
                        ReviewState.CONFIRMED,
                        ReviewState.EDITED,
                    ):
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
        fuzzy=n(ReviewReason.FUZZY),
        unlinked=n(ReviewReason.UNLINKED),
        failed_checks=n(ReviewReason.FAILED_CHECK),
        always_review=n(ReviewReason.ALWAYS_REVIEW),
    )
