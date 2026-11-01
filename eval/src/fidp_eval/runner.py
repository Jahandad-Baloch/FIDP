# FILE: eval/src/fidp_eval/runner.py
"""Benchmark runner and CLI: PDF -> geometry -> alignment -> score, over a dataset."""

import argparse
import subprocess
from collections.abc import Callable
from pathlib import Path
from statistics import fmean
from typing import Any

from fidp_contracts.alignment import AlignerConfig
from fidp_contracts.common import new_id, utcnow
from fidp_contracts.evaluation import (
    EvalCase,
    EvalCaseResult,
    EvalDataset,
    EvalMetrics,
    EvalRun,
    FieldScore,
)
from fidp_core.aligner import align_document
from fidp_core.doctypes import get_profile
from fidp_core.geometry.geometry_index import GeometryIndex
from fidp_core.geometry.layout_adapter import layout_from_geometry_dict

from .report import render_markdown
from .score import pointer_types, score_alignment

# Supplies the extraction for a case. None = feed the aligner the ground-truth extraction.
Extractor = Callable[[EvalCase, Path], dict[str, Any]]


def run_case(
    case: EvalCase,
    pdf: Path,
    cfg: AlignerConfig,
    *,
    extractor: Extractor | None = None,
    iou_threshold: float = 0.5,
) -> EvalCaseResult:
    """Align one document and score its links against the case's ground truth."""
    layout = layout_from_geometry_dict(GeometryIndex.build(str(pdf)).to_dict())
    profile = get_profile(case.spec.document_type)
    extraction = extractor(case, pdf) if extractor else case.truth.expected_extraction
    out = align_document(layout, extraction, profile, cfg)
    metrics, failures = score_alignment(
        out.provenance,
        case.truth,
        pointer_types(profile, extraction),
        extraction=None if extractor is None else extraction,
        iou_threshold=iou_threshold,
    )
    if out.report.json_items:
        metrics.row_match_rate = round(out.report.rows_matched / out.report.json_items, 4)
    return EvalCaseResult(
        case_id=case.case_id, metrics=metrics, report=out.report, failures=failures
    )


def aggregate(results: list[EvalCaseResult]) -> EvalMetrics:
    """Micro-average over links: counts are summed across cases before ratios are taken."""
    by_type: dict[str, FieldScore] = {}
    for r in results:
        for name, s in r.metrics.by_field_type.items():
            agg = by_type.setdefault(
                name,
                FieldScore(total=0, linked=0, correct=0, precision=0.0, recall=0.0),
            )
            agg.total += s.total
            agg.linked += s.linked
            agg.correct += s.correct
    for s in by_type.values():
        s.precision = round(s.correct / s.linked, 4) if s.linked else 0.0
        s.recall = round(s.correct / s.total, 4) if s.total else 0.0
    tot = sum(s.total for s in by_type.values())
    lnk = sum(s.linked for s in by_type.values())
    cor = sum(s.correct for s in by_type.values())
    metrics = [r.metrics for r in results]
    accs = [m.extraction_accuracy for m in metrics if m.extraction_accuracy is not None]
    rates = [m.row_match_rate for m in metrics if m.row_match_rate is not None]
    return EvalMetrics(
        link_precision=round(cor / lnk, 4) if lnk else 0.0,
        link_recall=round(cor / tot, 4) if tot else 0.0,
        coverage=round(lnk / tot, 4) if tot else 0.0,
        extraction_accuracy=round(fmean(accs), 4) if accs else None,
        mean_iou=round(fmean(m.mean_iou for m in metrics), 4) if metrics else 0.0,
        row_match_rate=round(fmean(rates), 4) if rates else None,
        by_field_type=by_type,
    )


def run_benchmark(
    dataset: EvalDataset,
    root: Path,
    *,
    cfg: AlignerConfig | None = None,
    extractor: Extractor | None = None,
    iou_threshold: float = 0.5,
    git_sha: str | None = None,
) -> EvalRun:
    """Run every case; `root` is the directory that case `pdf_path`s are relative to."""
    cfg = cfg or AlignerConfig()
    started = utcnow()
    cases = [
        run_case(c, root / c.pdf_path, cfg, extractor=extractor, iou_threshold=iou_threshold)
        for c in dataset.cases
    ]
    return EvalRun(
        run_id=new_id("eval"),
        dataset_id=dataset.dataset_id,
        started_at=started,
        finished_at=utcnow(),
        git_sha=git_sha,
        aligner=cfg,
        iou_threshold=iou_threshold,
        aggregate=aggregate(cases),
        cases=cases,
    )


def _git_sha() -> str | None:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def main(argv: list[str] | None = None) -> int:
    """CLI: `python -m fidp_eval dataset.json [--out report.md] [--iou 0.5]`."""
    ap = argparse.ArgumentParser(prog="fidp-eval", description="Run the FIDP alignment benchmark.")
    ap.add_argument("dataset", type=Path, help="EvalDataset JSON file")
    ap.add_argument("--out", type=Path, help="write the Markdown report here (default: stdout)")
    ap.add_argument("--json", type=Path, help="also write the full EvalRun as JSON")
    ap.add_argument("--iou", type=float, default=0.5, help="IoU threshold for a correct link")
    args = ap.parse_args(argv)

    dataset = EvalDataset.model_validate_json(args.dataset.read_text(encoding="utf-8"))
    run = run_benchmark(dataset, args.dataset.parent, iou_threshold=args.iou, git_sha=_git_sha())
    report = render_markdown(run)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report, encoding="utf-8")
    else:
        print(report)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(run.model_dump_json(indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
