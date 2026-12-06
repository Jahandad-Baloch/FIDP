# File: eval/src/fidp_eval/mutations.py
"""Tier-2 robustness benchmark: inject LLM-class errors into oracle extractions and
measure whether deterministic validation and/or provenance alignment catch them.

CLI: uv run python -m fidp_eval.mutations [--seeds 3] [--all-invoices] [--out r.md] [--json r.json] [--fail-under 0.95]
"""

from __future__ import annotations

import argparse
import copy
import random
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fidp_contracts.common import new_id, utcnow
from fidp_contracts.doctypes.bank_statement import BankStatementExtraction, BankStatementResult
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.doctypes.invoice import InvoiceExtraction, InvoiceResult
from fidp_contracts.evaluation import EvalCase, EvalDataset
from fidp_contracts.layout import LayoutIndex
from fidp_contracts.provenance import LinkStatus
from fidp_contracts.results import ValidationReport
from fidp_contracts.settings import HitlPolicy
from fidp_core.aligner import align_document, build_field_meta
from fidp_core.aligner.engine import AlignmentOutput
from fidp_core.doctypes import get_profile
from fidp_core.doctypes.bank_statement import build_document_info as stmt_info
from fidp_core.doctypes.invoice import build_document_info as inv_info
from fidp_core.geometry.geometry_index import GeometryIndex
from fidp_core.geometry.layout_adapter import layout_from_geometry_dict
from fidp_core.review import compute_review_items, summarize
from fidp_core.validation import validate_bank_statement, validate_invoice
from pydantic import BaseModel

FLAGGED = {LinkStatus.FUZZY, LinkStatus.UNLINKED, LinkStatus.AMBIGUOUS}
ARRAY_PTR = {DocumentType.BANK_STATEMENT: "/transactions", DocumentType.INVOICE: "/line_items"}


# ---- operators: fn(extraction, rng, doc_type) -> mutated pointers -------------
def _flip_digit(ex: dict[str, Any], rng: random.Random, dt: DocumentType) -> list[str]:
    if dt == DocumentType.BANK_STATEMENT:
        i = rng.randrange(len(ex["transactions"]))
        t = ex["transactions"][i]
        field = rng.choice([f for f in ("withdrawal", "deposit", "balance") if t.get(f)])
        ptr = f"/transactions/{i}/{field}"
    else:
        i = rng.randrange(len(ex["line_items"]))
        field = rng.choice(["amount", "unit_price"])
        ptr = f"/line_items/{i}/{field}"
        t = ex["line_items"][i]
    s = t[field]
    ds = [j for j, ch in enumerate(s) if ch.isdigit()]
    j = rng.choice(ds)
    t[field] = s[:j] + str((int(s[j]) + rng.randint(1, 9)) % 10) + s[j + 1 :]
    return [ptr]


def _swap_columns(ex: dict[str, Any], rng: random.Random, dt: DocumentType) -> list[str]:
    cands = [i for i, t in enumerate(ex["transactions"]) if t.get("withdrawal")]
    i = rng.choice(cands)
    t = ex["transactions"][i]
    t["deposit"], t["withdrawal"] = t["withdrawal"], None
    return [f"/transactions/{i}/deposit", f"/transactions/{i}/withdrawal"]


def _drop_row(ex: dict[str, Any], rng: random.Random, dt: DocumentType) -> list[str]:
    key = "transactions" if dt == DocumentType.BANK_STATEMENT else "line_items"
    i = rng.randrange(len(ex[key]))
    ex[key].pop(i)
    return [f"{ARRAY_PTR[dt]}/{i}"]


def _duplicate_row(ex: dict[str, Any], rng: random.Random, dt: DocumentType) -> list[str]:
    key = "transactions" if dt == DocumentType.BANK_STATEMENT else "line_items"
    i = rng.randrange(len(ex[key]))
    ex[key].insert(i + 1, copy.deepcopy(ex[key][i]))
    return [f"{ARRAY_PTR[dt]}/{i + 1}"]


def _fabricate_row(ex: dict[str, Any], rng: random.Random, dt: DocumentType) -> list[str]:
    key = "transactions" if dt == DocumentType.BANK_STATEMENT else "line_items"
    i = rng.randrange(len(ex[key]))
    row = copy.deepcopy(ex[key][i])
    amt_field = "withdrawal" if dt == DocumentType.BANK_STATEMENT else "amount"
    if row.get(amt_field):
        row[amt_field] = f"{float(row[amt_field]) + 13.37:.2f}"
    row["description"] = row["description"] + " adjustment"
    ex[key].insert(i + 1, row)
    return [f"{ARRAY_PTR[dt]}/{i + 1}"]


def _reorder_rows(ex: dict[str, Any], rng: random.Random, dt: DocumentType) -> list[str]:
    key = "transactions" if dt == DocumentType.BANK_STATEMENT else "line_items"
    i = rng.randrange(len(ex[key]) - 1)
    ex[key][i], ex[key][i + 1] = ex[key][i + 1], ex[key][i]
    return [f"{ARRAY_PTR[dt]}/{i}", f"{ARRAY_PTR[dt]}/{i + 1}"]


def _perturb_total(ex: dict[str, Any], rng: random.Random, dt: DocumentType) -> list[str]:
    field = "closing_balance" if dt == DocumentType.BANK_STATEMENT else "total"
    ex[field] = f"{float(ex[field]) + rng.choice([-7.0, 7.0, 0.5]):.2f}"
    return [f"/{field}"]


def _typo_description(ex: dict[str, Any], rng: random.Random, dt: DocumentType) -> list[str]:
    key = "transactions" if dt == DocumentType.BANK_STATEMENT else "line_items"
    i = rng.randrange(len(ex[key]))
    d = ex[key][i]["description"]
    j = rng.randrange(len(d))
    ex[key][i]["description"] = d[:j] + "x" + d[j + 1 :]
    return [f"{ARRAY_PTR[dt]}/{i}/description"]


# (name, fn, critical, statement_only)
OPERATORS: list[
    tuple[str, Callable[[dict[str, Any], random.Random, DocumentType], list[str]], bool, bool]
] = [
    ("flip_digit", _flip_digit, True, False),
    ("swap_columns", _swap_columns, True, True),
    ("drop_row", _drop_row, True, False),
    ("duplicate_row", _duplicate_row, True, False),
    ("fabricate_row", _fabricate_row, True, False),
    ("perturb_total", _perturb_total, True, False),
    ("reorder_rows", _reorder_rows, False, False),  # aligner should localize, not "fail"
    ("typo_description", _typo_description, False, False),
]


class MutationOutcome(BaseModel):
    case_id: str
    operator: str
    seed: int
    critical: bool
    mutated_pointers: list[str]
    validation_failed: bool
    alignment_flagged: bool
    flagged_pointers: list[str]
    detected: bool
    localized: bool


class OperatorStats(BaseModel):
    runs: int = 0
    detected: int = 0
    localized: int = 0


class MutationSuiteReport(BaseModel):
    run_id: str
    started_at: Any
    finished_at: Any
    outcomes: list[MutationOutcome]
    by_operator: dict[str, OperatorStats]
    critical_detection_recall: float
    localization_rate: float
    clean_false_positives: int
    clean_review_pending_median: float


def _validate(ex: dict[str, Any], dt: DocumentType) -> ValidationReport:
    if dt == DocumentType.BANK_STATEMENT:
        return validate_bank_statement(BankStatementExtraction.model_validate(ex))
    return validate_invoice(InvoiceExtraction.model_validate(ex))


def _flags(out: AlignmentOutput) -> tuple[bool, list[str]]:
    ptrs = [p for p, line in out.provenance.links.items() if line.status in FLAGGED]
    ptrs += list(out.report.unmatched_items)
    flagged = bool(ptrs) or bool(out.report.missing_rows)
    return flagged, ptrs


def _localized(
    mutated: list[str],
    flagged: list[str],
    unmatched: list[str],
    missing_rows: list[str],
    clean_anchors: dict[str, str],
) -> bool:
    # pointer-level evidence (field mutations, fabricated/unmatched items)
    if any(fp == mp or fp.startswith(mp + "/") for mp in mutated for fp in [*flagged, *unmatched]):
        return True
    # row-structure evidence: the physical row that lost/gained an item is reported
    return any(anchor in missing_rows for anchor in clean_anchors.values())


def _clean_review_pending(
    case: EvalCase, layout: LayoutIndex, out: AlignmentOutput, val: ValidationReport
) -> int:
    dt = case.spec.document_type
    ex = case.truth.expected_extraction
    res: BankStatementResult | InvoiceResult
    if dt == DocumentType.BANK_STATEMENT:
        stmt = BankStatementExtraction.model_validate(ex)
        res = BankStatementResult(
            result_id="r",
            document_id="d",
            run_id="x",
            version=1,
            schema_version="1.0",
            created_at=utcnow(),
            created_by="eval",
            document_info=stmt_info(stmt, len(layout.pages)),
            extraction=stmt,
            validation=val,
            node_ids=out.node_ids,
            provenance=out.provenance,
            field_meta=build_field_meta(out),
        )
    else:
        inv = InvoiceExtraction.model_validate(ex)
        res = InvoiceResult(
            result_id="r",
            document_id="d",
            run_id="x",
            version=1,
            schema_version="1.0",
            created_at=utcnow(),
            created_by="eval",
            document_info=inv_info(inv, len(layout.pages)),
            extraction=inv,
            validation=val,
            node_ids=out.node_ids,
            provenance=out.provenance,
            field_meta=build_field_meta(out),
        )
    return summarize(compute_review_items(res, HitlPolicy(auto_approve_when_clean=True))).pending


def run_mutation_suite(
    cases: list[tuple[EvalCase, Path]], *, seeds: int = 3
) -> MutationSuiteReport:
    import statistics

    outcomes: list[MutationOutcome] = []
    by_op: dict[str, OperatorStats] = {}
    false_positives = 0
    clean_pending: list[int] = []
    started = utcnow()

    for case, pdf in cases:
        dt = case.spec.document_type
        layout = layout_from_geometry_dict(GeometryIndex.build(str(pdf)).to_dict())
        profile = get_profile(dt)

        # Clean control: no flags, validation passes, measure HITL burden.
        clean = case.truth.expected_extraction
        val = _validate(clean, dt)
        out = align_document(layout, clean, profile)
        flagged, _ = _flags(out)
        if flagged or not val.passed:
            false_positives += 1
        clean_pending.append(_clean_review_pending(case, layout, out, val))

        for name, fn, critical, stmt_only in OPERATORS:
            if stmt_only and dt != DocumentType.BANK_STATEMENT:
                continue
            for seed in range(seeds):
                # crc32 (not hash()) so mutation targets are stable across processes/CI runs.
                rng = random.Random(
                    seed * 1000 + zlib.crc32(f"{case.case_id}:{name}".encode()) % 997
                )
                ex = copy.deepcopy(clean)
                mutated = fn(ex, rng, dt)
                val_m = _validate(ex, dt)
                out_m = align_document(layout, ex, profile)
                a_flag, a_ptrs = _flags(out_m)
                detected = (not val_m.passed) or a_flag

                # Row-structure localization evidence: which physical row did the
                # CLEAN alignment assign to each mutated pointer? If that row shows
                # up in missing_rows after the mutation, the error was localized even
                # when no pointer-level flag exists (drop/duplicate/reorder).
                clean_anchors: dict[str, str] = {}
                for mp in mutated:
                    clean_link = out.provenance.links.get(mp)
                    if clean_link is not None and clean_link.anchor_id:
                        clean_anchors[mp] = clean_link.anchor_id

                loc = _localized(
                    mutated,
                    a_ptrs,
                    list(out_m.report.unmatched_items),
                    list(out_m.report.missing_rows),
                    clean_anchors,
                )

                st = by_op.setdefault(name, OperatorStats())
                st.runs += 1
                st.detected += int(detected)
                st.localized += int(loc)
                outcomes.append(
                    MutationOutcome(
                        case_id=case.case_id,
                        operator=name,
                        seed=seed,
                        critical=critical,
                        mutated_pointers=mutated,
                        validation_failed=not val_m.passed,
                        alignment_flagged=a_flag,
                        flagged_pointers=a_ptrs,
                        detected=detected,
                        localized=loc,
                    )
                )

    crit = [o for o in outcomes if o.critical]
    return MutationSuiteReport(
        run_id=new_id("mut"),
        started_at=started,
        finished_at=utcnow(),
        outcomes=outcomes,
        by_operator=by_op,
        critical_detection_recall=round(sum(o.detected for o in crit) / len(crit), 4)
        if crit
        else 0.0,
        localization_rate=round(sum(o.localized for o in crit) / len(crit), 4) if crit else 0.0,
        clean_false_positives=false_positives,
        clean_review_pending_median=float(statistics.median(clean_pending))
        if clean_pending
        else 0.0,
    )


def render_mutation_markdown(r: MutationSuiteReport) -> str:
    lines = [
        f"## FIDP Robustness Benchmark `{r.run_id}`",
        "",
        f"Critical-error detection recall **{r.critical_detection_recall:.1%}** (gate ≥ 95%) · "
        f"localization **{r.localization_rate:.1%}** · clean false-positives **{r.clean_false_positives}** (gate = 0) · "
        f"clean review pending median **{r.clean_review_pending_median:.0f}**",
        "",
        "| Operator | Runs | Detected | Localized |",
        "|---|---|---|---|",
    ]
    for name, s in sorted(r.by_operator.items()):
        lines.append(f"| {name} | {s.runs} | {s.detected} | {s.localized} |")
    misses = [o for o in r.outcomes if o.critical and not o.detected]
    if misses:
        lines += ["", "### Undetected critical mutations", ""]
        for o in misses:
            lines.append(f"- `{o.case_id}` {o.operator} seed={o.seed} → {o.mutated_pointers}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    from fidp_eval.synthetic.invoice import generate_invoice_dataset
    from fidp_eval.synthetic.statement import generate_statement_dataset

    ap = argparse.ArgumentParser(prog="fidp-eval-mutations")
    ap.add_argument("--datasets-dir", type=Path, default=Path("eval/datasets"))
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--all-invoices", action="store_true")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--fail-under", type=float, default=0.95)
    args = ap.parse_args(argv)

    d = args.datasets_dir
    if not (d / "bank_statement_gold.json").exists():
        generate_statement_dataset(d)
    if not (d / "invoice_gold.json").exists():
        generate_invoice_dataset(d)

    cases: list[tuple[EvalCase, Path]] = []
    stmt = EvalDataset.model_validate_json((d / "bank_statement_gold.json").read_text())
    cases += [(c, d / c.pdf_path) for c in stmt.cases]
    inv = EvalDataset.model_validate_json((d / "invoice_gold.json").read_text())
    inv_cases = inv.cases if args.all_invoices else inv.cases[:1]
    cases += [(c, d / c.pdf_path) for c in inv_cases]

    report = run_mutation_suite(cases, seeds=args.seeds)
    md = render_mutation_markdown(report)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md, encoding="utf-8")
    else:
        print(md)
    if args.json:
        args.json.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    ok = report.critical_detection_recall >= args.fail_under and report.clean_false_positives == 0
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
