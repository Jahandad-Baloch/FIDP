import random
import time
from datetime import datetime

import pytest
from fidp_contracts.alignment import ManualLinkRequest, RealignRequest
from fidp_contracts.doctypes.bank_statement import BankStatementExtraction, BankStatementResult
from fidp_contracts.provenance import LinkStatus
from fidp_contracts.results import DocumentInfo
from fidp_core.aligner import align_document, build_field_meta, make_manual_link, realign
from fidp_core.aligner.rows import monotone_match
from fidp_core.doctypes import BANK_STATEMENT_PROFILE as PROFILE
from fidp_core.geometry.geometry_index import GeometryIndex
from fidp_core.geometry.layout_adapter import layout_from_geometry_dict

from ..synthetic_statement import P1, P2, make_pdf

MONTH = {"Apr": 4, "May": 5}


def _dec(s):
    return s.replace(",", "") if s else None


def build_extraction():
    txns = []
    for d, desc, cont, w, dep, bal in P1 + P2:
        mon, day = d.split()
        txns.append(
            {
                "date": f"2023-{MONTH[mon]:02d}-{int(day):02d}",
                "description": " ".join([desc] + cont),
                "withdrawal": _dec(w),
                "deposit": _dec(dep),
                "balance": _dec(bal),
            }
        )
    return {
        "institution": "Scotiabank",
        "account_holder": "MR JAHANDAD JAHANDAD",
        "account_number_masked": "90266 03346 85",
        "currency": "CAD",
        "period_start": "2023-04-18",
        "period_end": "2023-05-17",
        "opening_balance": "2620.34",
        "closing_balance": "965.17",
        "total_withdrawals": "3028.27",
        "total_deposits": "1373.10",
        "transactions": txns,
    }


@pytest.fixture(scope="module")
def layout(tmp_path_factory):
    d = tmp_path_factory.mktemp("pdf")
    make_pdf(str(d / "s.pdf"))
    return layout_from_geometry_dict(GeometryIndex.build(str(d / "s.pdf")).to_dict())


@pytest.fixture(scope="module")
def base(layout):
    return align_document(layout, build_extraction(), PROFILE)


def txn_rows(layout):
    return [r for r in layout.tables[0].rows if r.kind == "txn"]


def st(out, p):
    return out.provenance.links[p].status


# ---------------------------------------------------------------- happy path
def test_perfect_extraction_links_every_transaction_field(layout, base):
    links = base.provenance.links
    rows = txn_rows(layout)
    assert len(rows) == 22
    # duplicate amounts (many 1.00 / 20.00) each map to their own row, in order
    assert [links[f"/transactions/{i}"].anchor_id for i in range(22)] == [r.id for r in rows]
    for i, t in enumerate(build_extraction()["transactions"]):
        for f, v in t.items():
            if v is not None:
                assert st(base, f"/transactions/{i}/{f}") == LinkStatus.EXACT, (i, f)
    assert base.report.unmatched_items == [] and base.report.missing_rows == []
    assert base.report.rows_matched == 22 and base.report.json_items == 22


def test_field_links_point_at_the_right_cells(layout, base):
    rows = txn_rows(layout)
    link = base.provenance.links["/transactions/2/withdrawal"]  # May 1, 1,300.00
    cell_words = rows[2].cells["withdrawn"].word_ids
    assert link.spans[0].word_ids == cell_words and link.anchor_id == rows[2].id
    desc = base.provenance.links["/transactions/1/description"]  # wrapped, two lines
    assert len(desc.spans[0].rects) == 2


def test_twin_rows_are_flagged_and_capped(base):
    for i in (17, 19, 18, 20):  # identical May 16 rows
        link = base.provenance.links[f"/transactions/{i}"]
        assert "identical rows" in (link.note or "")
        assert base.provenance.links[f"/transactions/{i}/balance"].confidence <= 0.9
    assert base.provenance.links["/transactions/3/balance"].confidence > 0.97


def test_scalars(layout, base):
    L = base.provenance.links
    assert (
        st(base, "/opening_balance") == LinkStatus.EXACT
        and st(base, "/closing_balance") == LinkStatus.EXACT
    )
    # closing balance resolves to the summary block, not the table's running balance or closing row
    w = layout.words[[x.id for x in layout.words].index(L["/closing_balance"].spans[0].word_ids[0])]
    assert w.region == "value" and w.page == 1
    assert (
        st(base, "/total_withdrawals") == LinkStatus.EXACT
        and st(base, "/total_deposits") == LinkStatus.EXACT
    )
    assert (
        st(base, "/account_holder") == LinkStatus.EXACT and L["/account_holder"].spans[0].page == 1
    )
    assert st(base, "/account_number_masked") == LinkStatus.EXACT
    assert (
        st(base, "/period_start") == LinkStatus.EXACT
        and st(base, "/period_end") == LinkStatus.EXACT
    )
    assert st(base, "/currency") == LinkStatus.DERIVED
    assert st(base, "/institution") == LinkStatus.FUZZY  # only "www.scotiabank.com" printed


def test_report_and_contract_integration(base):
    r = base.report
    assert r.total_nodes == len(base.provenance.links) and r.coverage == 1.0
    assert r.untracked_pointers == []
    assert r.by_field_type["amount"].exact > 0 and r.by_field_type["object"].total == 22
    # provenance + node ids + field meta satisfy the ExtractionResult cross-checks
    res = BankStatementResult(
        result_id="r",
        document_id="d",
        run_id="x",
        version=1,
        schema_version="1.0",
        created_at=datetime.now(timezone.utc),
        created_by="system",
        document_info=DocumentInfo(),
        extraction=BankStatementExtraction.model_validate(build_extraction()),
        node_ids=base.node_ids,
        provenance=base.provenance,
        field_meta=build_field_meta(base),
    )
    assert BankStatementResult.model_validate_json(res.model_dump_json()) == res


def test_node_ids_are_stable_on_realignment(layout, base):
    again = align_document(layout, build_extraction(), PROFILE, existing_node_ids=base.node_ids)
    assert again.node_ids == base.node_ids


# ---------------------------------------------------------------- LLM mistakes
def test_hallucinated_balance_is_flagged_not_hidden(layout):
    ex = build_extraction()
    ex["transactions"][5]["balance"] = "9999.99"
    out = align_document(layout, ex, PROFILE)
    link = out.provenance.links["/transactions/5/balance"]
    assert (
        link.status == LinkStatus.FUZZY and link.confidence < 0.5 and "pdf='1,154.04'" in link.note
    )
    assert st(out, "/transactions/5/withdrawal") == LinkStatus.EXACT  # rest of the row still linked
    assert st(out, "/transactions/6/balance") == LinkStatus.EXACT


def test_closing_balance_mismatch_points_at_summary_value(layout):
    ex = build_extraction()
    ex["closing_balance"] = "111.11"
    out = align_document(layout, ex, PROFILE)
    link = out.provenance.links["/closing_balance"]
    assert link.status == LinkStatus.FUZZY and "pdf=965.17" in link.note and link.spans


def test_omitted_transaction_shows_as_missing_row(layout):
    ex = build_extraction()
    del ex["transactions"][4]
    out = align_document(layout, ex, PROFILE)
    assert out.report.missing_rows == [txn_rows(layout)[4].id]
    assert out.report.unmatched_items == []
    rows = txn_rows(layout)
    assert out.provenance.links["/transactions/4"].anchor_id == rows[5].id  # sequence realigned


def test_fabricated_transaction_is_unlinked(layout):
    ex = build_extraction()
    ex["transactions"].insert(
        7,
        {
            "date": "2023-05-02",
            "description": "Totally Invented Co",
            "withdrawal": "77.77",
            "deposit": None,
            "balance": "1000.00",
        },
    )
    out = align_document(layout, ex, PROFILE)
    assert out.report.unmatched_items == ["/transactions/7"]
    assert (
        st(out, "/transactions/7") == LinkStatus.UNLINKED
        and st(out, "/transactions/7/withdrawal") == LinkStatus.UNLINKED
    )
    rows = txn_rows(layout)
    assert out.provenance.links["/transactions/8"].anchor_id == rows[7].id


def test_withdrawal_deposit_swap_is_detected(layout):
    ex = build_extraction()
    t = ex["transactions"][0]
    t["withdrawal"], t["deposit"] = None, "344.22"
    out = align_document(layout, ex, PROFILE)
    link = out.provenance.links["/transactions/0/deposit"]
    assert link.status == LinkStatus.FUZZY and "column swap" in link.note and link.spans
    assert out.provenance.links["/transactions/0"].anchor_id == txn_rows(layout)[0].id


def test_reordered_items_still_find_their_rows(layout):
    ex = build_extraction()
    ex["transactions"][2], ex["transactions"][3] = ex["transactions"][3], ex["transactions"][2]
    out = align_document(layout, ex, PROFILE)
    rows = txn_rows(layout)
    assert out.provenance.links["/transactions/2"].anchor_id == rows[3].id
    assert out.provenance.links["/transactions/3"].anchor_id == rows[2].id
    notes = [out.provenance.links[f"/transactions/{i}"].note or "" for i in (2, 3)]
    assert any("out of order" in n for n in notes)


def test_evidence_prior_does_not_override_the_data(layout):
    ex = build_extraction()
    rows = txn_rows(layout)
    bad = {"/transactions/0": [rows[10].line_ids[0]]}  # wrong hint
    out = align_document(layout, ex, PROFILE, evidence=bad)
    assert out.provenance.links["/transactions/0"].anchor_id == rows[0].id


# ---------------------------------------------------------------- realign / manual
def test_realign_edit_moves_link_to_matching_cell(layout, base):
    prev = base.provenance.links["/transactions/0/withdrawal"]
    r = realign(
        layout,
        PROFILE,
        RealignRequest(pointer="/transactions/0/withdrawal", value="500.00", prev_link=prev),
        prev.node_id,
    )
    assert r.link.status == LinkStatus.EXACT and r.scope == "page"
    assert r.link.anchor_id == txn_rows(layout)[3].id


def test_realign_unchanged_value_stays_on_row(layout, base):
    prev = base.provenance.links["/transactions/0/withdrawal"]
    r = realign(
        layout,
        PROFILE,
        RealignRequest(pointer="/transactions/0/withdrawal", value="344.22", prev_link=prev),
        prev.node_id,
    )
    assert r.scope == "row" and r.link.status == LinkStatus.EXACT


def test_realign_value_not_in_document_keeps_old_cell_for_comparison(layout, base):
    prev = base.provenance.links["/transactions/0/withdrawal"]
    r = realign(
        layout,
        PROFILE,
        RealignRequest(pointer="/transactions/0/withdrawal", value="123.45", prev_link=prev),
        prev.node_id,
    )
    assert r.link.status == LinkStatus.FUZZY and "differs" in r.link.note and r.link.spans


def test_realign_scalar_and_manual_link(layout, base):
    r = realign(
        layout, PROFILE, RealignRequest(pointer="/closing_balance", value="2620.34"), "n_00000000aa"
    )
    assert r.link.status in (LinkStatus.EXACT, LinkStatus.FUZZY, LinkStatus.AMBIGUOUS)
    cell = txn_rows(layout)[1].cells["desc"]
    link = make_manual_link(
        layout,
        ManualLinkRequest(pointer="/transactions/1/description", word_ids=cell.word_ids),
        "n_00000000bb",
    )
    assert (
        link.status == LinkStatus.MANUAL
        and link.method == "manual"
        and len(link.spans[0].rects) == 2
    )
    with pytest.raises(ValueError):
        make_manual_link(layout, ManualLinkRequest(pointer="/x", word_ids=["nope"]), "n_00000000cc")


# ---------------------------------------------------------------- scale
def test_dp_scales_to_large_statements():
    n = 600
    random.seed(1)
    S = [[random.random() * 0.5 for _ in range(n)] for _ in range(n)]
    for i in range(n):
        S[i][i] = 1.0
    t = time.perf_counter()
    pairs = monotone_match(S, 0.55)
    assert pairs == {i: i for i in range(n)} and time.perf_counter() - t < 5
