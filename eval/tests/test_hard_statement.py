# File: eval/tests/test_hard_statement.py
"""Hard-split generator must produce capturable, exhaustive, non-overlapping truth."""

import pytest
from fidp_core.doctypes import BANK_STATEMENT_PROFILE
from fidp_eval.score import linkable_pointers
from fidp_eval.synthetic.statement import (
    build_hard_statement_case,
    generate_statement_dataset,
    generate_statement_hard_dataset,
)


@pytest.mark.parametrize("seed", [11, 23, 47])
def test_hard_case_truth_captures_and_is_exhaustive(tmp_path, seed):
    case = build_hard_statement_case(tmp_path / f"h{seed}.pdf", seed=seed)
    linkable = linkable_pointers(BANK_STATEMENT_PROFILE, case.truth.expected_extraction)
    assert {tl.pointer for tl in case.truth.links} == linkable
    assert all(tl.rects for tl in case.truth.links)


def test_generators_write_expected_files(tmp_path):
    generate_statement_dataset(tmp_path)
    generate_statement_hard_dataset(tmp_path)
    assert (tmp_path / "bank_statement_gold.json").exists()
    assert (tmp_path / "statement_hard.json").exists()
