# FILE: packages/core/tests/test_review.py
from fidp_contracts.results import CheckStatus, ReviewState, ValidationCheck, ValidationReport
from fidp_contracts.settings import HitlPolicy
from fidp_contracts.testing import make_result
from fidp_core.review import ReviewReason, compute_review_items, summarize


def test_review_items_and_summary():
    res, _n1, _n2 = make_result(
        validation=ValidationReport(
            checks=[
                ValidationCheck(
                    id="balance_chain",
                    status=CheckStatus.FAILED,
                    message="mismatch",
                    pointers=["/transactions/0/balance"],
                )
            ]
        )
    )
    policy = HitlPolicy(
        confidence_threshold=0.85, per_field_thresholds={"/transactions/*/balance": 0.995}
    )

    items = {i.pointer: i for i in compute_review_items(res, policy)}
    assert ReviewReason.LOW_CONFIDENCE in items["/transactions/0/withdrawal"].reasons
    assert {ReviewReason.UNLINKED, ReviewReason.FAILED_CHECK, ReviewReason.LOW_CONFIDENCE} <= set(
        items["/transactions/0/balance"].reasons
    )
    s = summarize(list(items.values()))
    assert (s.pending, s.unlinked, s.failed_checks, s.low_confidence) == (2, 1, 1, 2)

    # confirming a field removes it; raising tolerance changes the queue instantly
    res.field_meta["/transactions/0/balance"].review_state = ReviewState.CONFIRMED
    assert [
        i.pointer for i in compute_review_items(res, HitlPolicy(confidence_threshold=0.5))
    ] == []
