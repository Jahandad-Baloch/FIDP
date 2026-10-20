"""Scoring for the evaluation harness: does each JSON value link to the right place in the PDF?"""

from fidp_contracts.alignment import LayoutProfile
from fidp_contracts.evaluation import EvalFailure, EvalMetrics, EvalRun, FieldScore, GroundTruth
from fidp_contracts.provenance import LinkStatus, ProvenanceMap
from fidp_core.aligner.engine import get_ptr, iter_leaves

USABLE = {LinkStatus.EXACT, LinkStatus.FUZZY, LinkStatus.MANUAL}


def rect_inter(a, b) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def area(r) -> float:
    return max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])


def rects_iou(a: list, b: list) -> float:
    """IoU of two sets of (non-overlapping, per-line) rects on the same page."""
    inter = sum(rect_inter(x, y) for x in a for y in b)
    union = sum(map(area, a)) + sum(map(area, b)) - inter
    return inter / union if union > 0 else 0.0


def pointer_types(profile: LayoutProfile, extraction: dict) -> dict[str, str]:
    out = {s.pointer: s.type for s in profile.scalars}
    for b in profile.arrays:
        for i, _ in enumerate(get_ptr(extraction, b.pointer) or []):
            out[f"{b.pointer}/{i}"] = "object"
            for f, fb in b.fields.items():
                out[f"{b.pointer}/{i}/{f}"] = fb.type
    return out


def score_alignment(
    prov: ProvenanceMap,
    truth: GroundTruth,
    ptypes: dict[str, str],
    *,
    extraction: dict | None = None,
    iou_threshold: float = 0.5,
) -> tuple[EvalMetrics, list[EvalFailure]]:
    stats: dict[str, dict[str, int]] = {}
    ious, failures = [], []
    truth_ptrs = {t.pointer for t in truth.links}
    for t in truth.links:
        st = stats.setdefault(
            ptypes.get(t.pointer, "unknown"), {"total": 0, "linked": 0, "correct": 0}
        )
        st["total"] += 1
        link = prov.links.get(t.pointer)
        spans = [s for s in (link.spans if link else []) if s.page == t.page]
        if link is None or link.status not in USABLE or not link.spans:
            failures.append(
                EvalFailure(
                    pointer=t.pointer,
                    kind="missed_link",
                    detail=link.status.value if link else "no link",
                )
            )
            continue
        st["linked"] += 1
        iou = rects_iou([r for s in spans for r in s.rects], list(t.rects)) if spans else 0.0
        ious.append(iou)
        if iou >= iou_threshold:
            st["correct"] += 1
        else:
            failures.append(EvalFailure(pointer=t.pointer, kind="wrong_link", iou=round(iou, 3)))
    for ptr, link in prov.links.items():
        if ptr not in truth_ptrs and link.status in USABLE and ptypes.get(ptr) != "object":
            failures.append(EvalFailure(pointer=ptr, kind="spurious_link"))

    by_type = {
        k: FieldScore(
            **v,
            precision=round(v["correct"] / v["linked"], 4) if v["linked"] else 0.0,
            recall=round(v["correct"] / v["total"], 4) if v["total"] else 0.0,
        )
        for k, v in stats.items()
    }
    tot = sum(v["total"] for v in stats.values())
    lnk = sum(v["linked"] for v in stats.values())
    cor = sum(v["correct"] for v in stats.values())

    acc = None
    if extraction is not None:
        leaves = list(iter_leaves(truth.expected_extraction))
        wrong = [
            p
            for p in leaves
            if str(get_ptr(extraction, p)) != str(get_ptr(truth.expected_extraction, p))
        ]
        failures += [EvalFailure(pointer=p, kind="wrong_value") for p in wrong]
        acc = round(1 - len(wrong) / len(leaves), 4) if leaves else None

    return EvalMetrics(
        link_precision=round(cor / lnk, 4) if lnk else 0.0,
        link_recall=round(cor / tot, 4) if tot else 0.0,
        coverage=round(lnk / tot, 4) if tot else 0.0,
        extraction_accuracy=acc,
        mean_iou=round(sum(ious) / len(ious), 4) if ious else 0.0,
        by_field_type=by_type,
    ), failures


def render_markdown(run: EvalRun) -> str:
    a = run.aggregate
    lines = [
        f"### Evaluation `{run.run_id}` on `{run.dataset_id}` ({len(run.cases)} documents, IoU >= {run.iou_threshold})",
        "",
        f"Link precision **{a.link_precision:.1%}** · recall **{a.link_recall:.1%}** · coverage **{a.coverage:.1%}** · "
        f"mean IoU **{a.mean_iou:.2f}**",
        "",
        "| Field type | Links | Linked | Correct | Precision | Recall |",
        "|---|---|---|---|---|---|",
    ]
    for name, s in sorted(a.by_field_type.items()):
        lines.append(
            f"| {name} | {s.total} | {s.linked} | {s.correct} | {s.precision:.1%} | {s.recall:.1%} |"
        )
    return "\n".join(lines) + "\n"
