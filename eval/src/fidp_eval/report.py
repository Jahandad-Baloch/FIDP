# eval/src/fidp_eval/report.py
"""Markdown evaluation scorecard generator for FIDP benchmarks.
gate table driven by gates.GatePolicy)."""

from __future__ import annotations

import statistics

from fidp_contracts.evaluation import EvalRun

from .gates import GENERIC_GATES, GatePolicy, evaluate_gates


def render_markdown(run: EvalRun, policy: GatePolicy | None = None) -> str:
    policy = policy or GENERIC_GATES
    a = run.aggregate
    latencies = [
        c.report.timings_ms["total"]
        for c in run.cases
        if c.report and c.report.timings_ms and "total" in c.report.timings_ms
    ]
    p50 = f"{statistics.median(latencies):.1f}ms" if latencies else "N/A"
    p95 = (
        f"{statistics.quantiles(latencies, n=20)[18]:.1f}ms"
        if len(latencies) >= 20
        else (f"{max(latencies):.1f}ms" if latencies else "N/A")
    )

    lines = [
        f"### Evaluation `{run.run_id}` on `{run.dataset_id}` ({len(run.cases)} documents, IoU >= {run.iou_threshold})",
        "",
        f"Link precision **{a.link_precision:.1%}** · recall **{a.link_recall:.1%}** · coverage **{a.coverage:.1%}** · mean IoU **{a.mean_iou:.2f}**",
    ]
    if a.extraction_accuracy is not None:
        lines.append(f"Extraction accuracy **{a.extraction_accuracy:.1%}**")
    lines += [
        "",
        f"## FIDP Alignment Benchmark: `{run.dataset_id}`",
        "",
        f"- **Run ID:** `{run.run_id}`",
        f"- **Documents Evaluated:** `{len(run.cases)}`",
        f"- **IoU Overlap Threshold:** `>={run.iou_threshold}`",
        f"- **Git SHA:** `{run.git_sha or 'local-dev'}`",
        f"- **Execution Latency:** p50 `{p50}` · p95 `{p95}`",
        "",
        "### Key Performance Indicators",
        "",
        "| Metric | Score | Gate Threshold | Status |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for g in evaluate_gates(a, policy):
        actual = (
            f"{g.actual:.1%}"
            if g.actual is not None and g.name != "mean_iou"
            else (f"{g.actual:.2f}" if g.actual is not None else "N/A")
        )
        thr = f"{g.threshold:.2f}" if g.name == "mean_iou" else f"{g.threshold:.1%}"
        lines.append(
            f"| **{g.name}** | **{actual}** | ≥ {thr} | {'✅ PASS' if g.passed else '❌ FAIL'} |"
        )

    lines += [
        "",
        "### Field-Type Breakdown",
        "",
        "| Field type | Links | Linked | Correct | Precision | Recall |",
        "|---|---|---|---|---|---|",
    ]
    for name, s in sorted(a.by_field_type.items()):
        lines.append(
            f"| {name} | {s.total} | {s.linked} | {s.correct} | {s.precision:.1%} | {s.recall:.1%} |"
        )

    lines += [
        "",
        "### Evaluated Case Summaries",
        "",
        "| Case ID | Precision | Recall | Mean IoU | Failures |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for c in run.cases:
        kinds: dict[str, int] = {}
        for f in c.failures:
            kinds[f.kind] = kinds.get(f.kind, 0) + 1
        summary = ", ".join(f"{k}*{v}" for k, v in sorted(kinds.items())) or "None (clean)"
        lines.append(
            f"| `{c.case_id}` | {c.metrics.link_precision:.1%} | {c.metrics.link_recall:.1%} | {c.metrics.mean_iou:.2f} | {summary} |"
        )
    lines.append("")
    return "\n".join(lines)
