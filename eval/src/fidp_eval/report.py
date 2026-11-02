# eval/src/fidp_eval/report.py
"""Markdown evaluation scorecard generator for FIDP benchmarks."""

from __future__ import annotations

import statistics

from fidp_contracts.evaluation import EvalRun


def render_markdown(run: EvalRun) -> str:
    """Render a comprehensive GitHub-flavored Markdown evaluation scorecard."""
    a = run.aggregate
    total_cases = len(run.cases)

    # Calculate execution latency percentiles from case reports
    latencies: list[float] = []
    for c in run.cases:
        if c.report and c.report.timings_ms and "total" in c.report.timings_ms:
            latencies.append(c.report.timings_ms["total"])

    p50_latency = f"{statistics.median(latencies):.1f}ms" if latencies else "N/A"
    p95_latency = (
        f"{statistics.quantiles(latencies, n=20)[18]:.1f}ms"
        if len(latencies) >= 20
        else (f"{max(latencies):.1f}ms" if latencies else "N/A")
    )
    # eval/src/fidp_eval/report.py
    # (Lines 24-58)

    lines = [
        f"### Evaluation `{run.run_id}` on `{run.dataset_id}` ({total_cases} documents, IoU >= {run.iou_threshold})",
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
        f"- **Documents Evaluated:** `{total_cases}`",
        f"- **IoU Overlap Threshold:** `>={run.iou_threshold}`",
        f"- **Git SHA:** `{run.git_sha or 'local-dev'}`",
        f"- **Execution Latency:** p50 `{p50_latency}` · p95 `{p95_latency}`",
        "",
        "### Key Performance Indicators",
        "",
        "| Metric | Score | Gate Threshold | Status |",
        "| :--- | :--- | :--- | :--- |",
        f"| **Link Precision** | **{a.link_precision:.1%}** | $\\ge 90.0\\%$ | {'✅ PASS' if a.link_precision >= 0.90 else '❌ FAIL'} |",
        f"| **Link Recall** | **{a.link_recall:.1%}** | $\\ge 85.0\\%$ | {'✅ PASS' if a.link_recall >= 0.85 else '❌ FAIL'} |",
        f"| **Field Coverage** | **{a.coverage:.1%}** | $\\ge 90.0\\%$ | {'✅ PASS' if a.coverage >= 0.90 else '❌ FAIL'} |",
        f"| **Mean Bounding IoU** | **{a.mean_iou:.2f}** | $\\ge 0.70$ | {'✅ PASS' if a.mean_iou >= 0.70 else '❌ FAIL'} |",
    ]

    if a.row_match_rate is not None:
        lines.append(
            f"| **Row Match Rate** | **{a.row_match_rate:.1%}** | $\\ge 90.0\\%$ | {'✅ PASS' if a.row_match_rate >= 0.90 else '❌ FAIL'} |"
        )

    lines += [
        "",
        "### Field-Type Breakdown",
        "",
        "| Field type | Links | Linked | Correct | Precision | Recall |",
        "|---|---|---|---|---|---|",
    ]

    for name, s in sorted(a.by_field_type.items()):
        cells = [
            name,
            str(s.total),
            str(s.linked),
            str(s.correct),
            f"{s.precision:.1%}",
            f"{s.recall:.1%}",
        ]
        lines.append("| " + " | ".join(cells) + " |")

    lines += [
        "",
        "### Evaluated Case Summaries",
        "",
        "| Case ID | Precision | Recall | Mean IoU | Failures |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]

    for c in run.cases:
        m = c.metrics
        fail_summary = f"{len(c.failures)} error(s)" if c.failures else "None (clean)"
        lines.append(
            f"| `{c.case_id}` | {m.link_precision:.1%} | {m.link_recall:.1%} | {m.mean_iou:.2f} | {fail_summary} |"
        )

    lines.append("")
    return "\n".join(lines)
