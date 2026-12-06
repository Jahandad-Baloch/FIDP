# FILE: eval/tests/test_geometry_index.py
"""Geometry index against the synthetic statement's known ground truth.

Lives in eval (not core) because it needs the PDF generator, and core must not import eval.
"""

from decimal import Decimal

import pytest
from fidp_core.geometry.geometry_index import GeometryIndex
from fidp_eval.synthetic.statement import expected_rows, make_pdf


@pytest.fixture(scope="module")
def ix(tmp_path_factory) -> GeometryIndex:
    pdf = tmp_path_factory.mktemp("pdf") / "synthetic_statement.pdf"
    make_pdf(str(pdf))
    return GeometryIndex.build(str(pdf))


def test_rows_match_ground_truth(ix: GeometryIndex) -> None:
    truth = expected_rows()
    assert len(ix.rows) == len(truth)
    for r, (kind, w, d, b) in zip(ix.rows, truth, strict=True):
        assert r.kind == kind, r.id
        assert r.values.get("withdrawn") == w, (r.id, "withdrawn")
        assert r.values.get("deposited") == d, (r.id, "deposited")
        bal = r.values["balance"]
        assert bal is not None, (r.id, "balance")
        assert Decimal(bal) == Decimal(b), (r.id, "balance")


def test_checks_pass(ix: GeometryIndex) -> None:
    assert ix.checks["balance_chain_failures"] == []
    assert ix.checks["summary_withdrawals_match"]
    assert ix.checks["summary_deposits_match"]


def test_multiline_description_has_one_rect_per_line(ix: GeometryIndex) -> None:
    assert len(ix.rows[1].cells["desc"].rects) == 2


def test_duplicate_amounts_map_to_distinct_rows(ix: GeometryIndex) -> None:
    ones = [
        r.id
        for r in ix.rows
        if r.values.get("withdrawn") == "1.00" or r.values.get("deposited") == "1.00"
    ]
    assert len(set(ones)) == len(ones) == 6


def test_side_by_side_blocks_stay_separate_segments(ix: GeometryIndex) -> None:
    acct = [s for s in ix.segments if s.text == "Your account number:"]
    line_ids = [ln.id for ln in ix.lines]
    assert acct
    assert len(ix.lines[line_ids.index(acct[0].line)].seg_ids) == 2


def test_pdf_to_data_hit_test(ix: GeometryIndex) -> None:
    wid = ix.rows[3].cells["withdrawn"].word_ids[0]  # May 1 Withdrawal, 1,300.00
    wd = ix.word(wid)
    hit = ix.hit_test(wd.page, (wd.x0 + wd.x1) / 2, (wd.top + wd.bottom) / 2)
    assert hit is not None
    assert hit.id == wid
    assert hit.role == "withdrawn"
    row = ix.row_at(wd.page, wd.top + 1)
    assert row is not None
    assert row.id == ix.rows[3].id


def test_data_to_pdf_spans(ix: GeometryIndex) -> None:
    spans = ix.spans_for(ix.rows[1].cells["desc"].word_ids)
    assert spans
    assert "word_ids" in spans[0]  # Verifies snake_case word_ids (Issue A)
    assert "wordIds" not in spans[0]


def test_word_region_taxonomy(ix: GeometryIndex) -> None:
    valid_regions = {"other", "furniture", "table_header", "table", "label", "value"}
    regions_found = {w.region for w in ix.words}
    assert regions_found.issubset(valid_regions)
    assert "header" not in regions_found  # Verifies Issue B


def test_label_values_have_ref_and_id(ix: GeometryIndex) -> None:
    assert len(ix.label_values) > 0
    kv = ix.label_values[0]
    assert "id" in kv
    val_word = ix.word(kv["value_word_ids"][0])
    assert val_word.ref == kv["id"]  # Verifies Issue C
    assert val_word.region == "value"
