# File: eval/tests/test_truth_ledger.py
"""Truth-independence gates: ledger rects must be exact, per-row, and exhaustive."""

from fidp_core.doctypes import BANK_STATEMENT_PROFILE
from fidp_eval.score import linkable_pointers
from fidp_eval.synthetic.invoice import DATASET_CONFIGS, build_synthetic_invoice_case
from fidp_eval.synthetic.statement import build_statement_eval_case, expected_extraction


def test_invoice_quantity_truth_is_single_row(tmp_path):
    # Regression for F2: Nordic qty="1" previously merged two rows into one rect.
    cfg = next(c for c in DATASET_CONFIGS if c["case_id"] == "case_nordic_logistics")
    case = build_synthetic_invoice_case(tmp_path / "nordic.pdf", cfg)
    links = {tl.pointer: tl for tl in case.truth.links}
    q0, q1 = links["/line_items/0/quantity"], links["/line_items/1/quantity"]
    assert len(q0.rects) == 1 and len(q1.rects) == 1
    assert q0.rects[0][3] - q0.rects[0][1] < 12  # one 9pt line, not a 45pt two-row union
    assert q0.rects[0] != q1.rects[0]


def test_invoice_description_truth_has_no_cross_row_bleed(tmp_path):
    # Regression for F1: "Cloud"/"Dual" substring matches across rows.
    cfg = next(c for c in DATASET_CONFIGS if c["case_id"] == "case_techcorp_hardware")
    case = build_synthetic_invoice_case(tmp_path / "tc.pdf", cfg)
    links = {tl.pointer: tl for tl in case.truth.links}
    expected_lines = {i: 1 + len(cfg["items"][i][4]) for i in range(len(cfg["items"]))}
    bands = []
    for i, n in expected_lines.items():
        rects = links[f"/line_items/{i}/description"].rects
        assert len(rects) == n
        bands.append((min(r[1] for r in rects), max(r[3] for r in rects)))
    for a in range(len(bands)):
        for b in range(a + 1, len(bands)):
            assert bands[a][1] < bands[b][0] or bands[b][1] < bands[a][0]  # disjoint row bands


def test_statement_truth_is_exhaustive_over_linkable_leaves(tmp_path):
    case = build_statement_eval_case(tmp_path / "s.pdf")
    linkable = linkable_pointers(BANK_STATEMENT_PROFILE, expected_extraction())
    annotated = {tl.pointer for tl in case.truth.links}
    assert annotated == linkable
