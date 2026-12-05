# FILE: eval/src/fidp_eval/runner.py
"""Benchmark runner and CLI: PDF -> geometry -> (extract) -> alignment -> score -> gates."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time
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

from .gates import evaluate_gates, gates_passed, policy_for
from .report import render_markdown
from .score import pointer_types, score_alignment

Extractor = Callable[[EvalCase, Path], dict[str, Any]]


def run_case(
    case: EvalCase,
    pdf: Path,
    cfg: AlignerConfig,
    *,
    extractor: Extractor | None = None,
    iou_threshold: float = 0.5,
) -> EvalCaseResult:
    t0 = time.perf_counter()
    layout = layout_from_geometry_dict(GeometryIndex.build(str(pdf)).to_dict())
    t_geom = time.perf_counter()

    profile = get_profile(case.spec.document_type)
    extraction = extractor(case, pdf) if extractor else case.truth.expected_extraction
    t_extract = time.perf_counter()

    out = align_document(layout, extraction, profile, cfg)
    t_align = time.perf_counter()

    metrics, failures = score_alignment(
        out.provenance,
        case.truth,
        pointer_types(profile, extraction),
        extraction=None if extractor is None else extraction,
        iou_threshold=iou_threshold,
    )
    if out.report.json_items:
        metrics.row_match_rate = round(out.report.rows_matched / out.report.json_items, 4)

    # F5 fix: populate timings so report.py latency percentiles are real.
    out.report.timings_ms = {
        "geometry": round((t_geom - t0) * 1000, 2),
        "extract": round((t_extract - t_geom) * 1000, 2),
        "align": round((t_align - t_extract) * 1000, 2),
        "total": round((t_align - t0) * 1000, 2),
    }
    return EvalCaseResult(
        case_id=case.case_id, metrics=metrics, report=out.report, failures=failures
    )


def aggregate(results: list[EvalCaseResult]) -> EvalMetrics:
    """Micro-average over links (counts summed before ratios). mean_iou stays macro over cases."""
    by_type: dict[str, FieldScore] = {}
    for r in results:
        for name, s in r.metrics.by_field_type.items():
            agg = by_type.setdefault(
                name, FieldScore(total=0, linked=0, correct=0, precision=0.0, recall=0.0)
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
    ap = argparse.ArgumentParser(prog="fidp-eval", description="Run the FIDP alignment benchmark.")
    ap.add_argument("dataset", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--iou", type=float, default=0.5)
    ap.add_argument("--extractor", choices=["oracle", "noise"], default="oracle")
    ap.add_argument("--noise-rate", type=float, default=0.05)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument(
        "--fail-on-gate", action="store_true", help="exit 1 if any quality gate fails (use in CI)"
    )
    args = ap.parse_args(argv)

    dataset = EvalDataset.model_validate_json(args.dataset.read_text(encoding="utf-8"))
    extractor: Extractor | None = None
    extractor_id = "oracle"
    if args.extractor == "noise":
        from .extractors import make_noise_extractor

        extractor = make_noise_extractor(rate=args.noise_rate, seed=args.seed)
        extractor_id = f"noise(rate={args.noise_rate},seed={args.seed})"

    run = run_benchmark(
        dataset,
        args.dataset.parent,
        extractor=extractor,
        iou_threshold=args.iou,
        git_sha=_git_sha(),
    )
    policy = policy_for(dataset.document_type)
    if extractor is not None and policy.extraction_accuracy is None:
        policy = policy.model_copy(update={"extraction_accuracy": 0.90})
    gate_results = evaluate_gates(run.aggregate, policy)

    report = render_markdown(run, policy=policy)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report, encoding="utf-8")
    else:
        print(report)

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(run.model_dump_json(indent=2), encoding="utf-8")
        manifest = {
            "dataset_id": dataset.dataset_id,
            "dataset_version": dataset.version,
            "dataset_sha256": hashlib.sha256(args.dataset.read_bytes()).hexdigest(),
            "extractor": extractor_id,
            "iou_threshold": args.iou,
            "git_sha": run.git_sha,
            "run_id": run.run_id,
            "gates": [g.model_dump() for g in gate_results],
            "gates_passed": gates_passed(gate_results),
        }
        args.json.with_suffix(".manifest.json").write_text(json.dumps(manifest, indent=2))

    return 0 if (gates_passed(gate_results) or not args.fail_on_gate) else 1


if __name__ == "__main__":
    raise SystemExit(main())
