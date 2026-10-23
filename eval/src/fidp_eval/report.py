# FILE: eval/src/fidp_eval/report.py
"""Markdown report for an evaluation run."""

from fidp_contracts.evaluation import EvalRun


def render_markdown(run: EvalRun) -> str:
    """Summary line, aggregate metrics and a per-field-type table."""
    a = run.aggregate
    lines = [
        f"### Evaluation `{run.run_id}` on `{run.dataset_id}` "
        f"({len(run.cases)} documents, IoU >= {run.iou_threshold})",
        "",
        f"Link precision **{a.link_precision:.1%}** · recall **{a.link_recall:.1%}** · "
        f"coverage **{a.coverage:.1%}** · mean IoU **{a.mean_iou:.2f}**",
    ]
    if a.extraction_accuracy is not None:
        lines.append(f"Extraction accuracy **{a.extraction_accuracy:.1%}**")
    lines += [
        "",
        "| Field type | Links | Linked | Correct | Precision | Recall |",
        "|---|---|---|---|---|---|",
    ]
    for name, s in sorted(a.by_field_type.items()):
        cells = [name, s.total, s.linked, s.correct, f"{s.precision:.1%}", f"{s.recall:.1%}"]
        lines.append("| " + " | ".join(map(str, cells)) + " |")
    return "\n".join(lines) + "\n"
