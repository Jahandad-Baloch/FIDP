# FILE: packages/core/src/fidp_core/review.py
"""Review-queue computation. Mirrored in the client (TS) so threshold changes apply instantly."""

from typing import Any

from fidp_contracts.documents import ReviewItem, ReviewReason, ReviewSummary
from fidp_contracts.provenance import LinkStatus
from fidp_contracts.results import CheckStatus, ExtractionResult, ReviewState
from fidp_contracts.settings import HitlPolicy

from fidp_core.pointers import get_ptr


def compute_review_items(
    result: ExtractionResult[Any, Any], policy: HitlPolicy
) -> list[ReviewItem]:
    reasons: dict[str, set[ReviewReason]] = {}
    extraction_data: Any = (
        result.extraction.model_dump(mode="python")
        if hasattr(result.extraction, "model_dump")
        else (result.extraction or {})
    )

    def add(ptr: str, why: ReviewReason) -> None:
        reasons.setdefault(ptr, set()).add(why)

    for ptr, meta in result.field_meta.items():
        if meta.review_state in (ReviewState.CONFIRMED, ReviewState.EDITED):
            continue

        # Ignore parent object/array containers (e.g. /transactions/0); review only addressable leaves
        raw_val = get_ptr(extraction_data, ptr)
        if isinstance(raw_val, dict | list):
            continue

        # If field has no value in extraction (e.g. withdrawal on a deposit), it is NOT unlinked
        if raw_val is None:
            continue

        # Low Confidence check
        if meta.confidence is not None and meta.confidence < policy.threshold_for(ptr):
            add(ptr, ReviewReason.LOW_CONFIDENCE)

        # Link Status checks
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

    # Validation Checks
    if policy.review_failed_checks:
        for check in result.validation.checks:
            if check.status == CheckStatus.FAILED:
                for ptr in check.pointers:
                    # Do not flag parent objects if specific child pointers exist
                    val = get_ptr(extraction_data, ptr)
                    if isinstance(val, dict | list) or val is None:
                        continue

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
    def n(reason: ReviewReason) -> int:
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
