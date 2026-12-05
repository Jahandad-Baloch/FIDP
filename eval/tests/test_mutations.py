# File: eval/tests/test_mutations.py
"""Tier-2 CI gate: deterministic validation + provenance must catch injected errors."""

import pytest
from fidp_eval.mutations import run_mutation_suite
from fidp_eval.synthetic.invoice import build_synthetic_invoice_case
from fidp_eval.synthetic.statement import build_statement_eval_case


@pytest.fixture(scope="module")
def suite(tmp_path_factory):
    d = tmp_path_factory.mktemp("mut")
    stmt = build_statement_eval_case(d / "s.pdf")
    inv = build_synthetic_invoice_case(d / "i.pdf")
    return run_mutation_suite([(stmt, d / "s.pdf"), (inv, d / "i.pdf")], seeds=2)


def test_critical_error_detection_recall(suite):
    assert suite.critical_detection_recall >= 0.95, suite.by_operator


def test_clean_controls_have_zero_false_positives(suite):
    assert suite.clean_false_positives == 0


def test_error_localization(suite):
    assert suite.localization_rate >= 0.80
