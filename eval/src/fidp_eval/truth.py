# File: eval/src/fidp_eval/truth.py
"""Independent ground-truth capture: a draw ledger records exact renderer positions,
and rects are resolved against raw pdfplumber words scoped to each drawn span.

Independence contract:
  * NEVER imports GeometryIndex / layout_adapter (the components under test).
  * Exact token equality inside the span's x-range and baseline band; raises on mismatch.
  * Residual shared primitive: pdfplumber word segmentation (documented, low-level).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pdfplumber
from fidp_contracts.common import Rect
from fidp_contracts.evaluation import GroundTruthLink
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas


class TruthCaptureError(RuntimeError):
    """Raised when rendered words do not exactly match the draw ledger (fail loud)."""


@dataclass
class DrawnSpan:
    page: int
    tag: str
    text: str
    x0: float
    x1: float
    baseline_top: float  # distance from page top to the text baseline
    size: float


class DrawLedger:
    """Wrap reportlab draw calls; record truth spans without changing PDF bytes."""

    def __init__(self, page_height: float) -> None:
        self.H = page_height
        self.page = 1
        self.spans: list[DrawnSpan] = []

    def next_page(self) -> None:
        self.page += 1

    def _record(self, x0: float, x1: float, y: float, text: str, size: float, tag: str) -> None:
        self.spans.append(DrawnSpan(self.page, tag, text, x0, x1, self.H - y, size))

    def draw(
        self,
        c: canvas.Canvas,
        x: float,
        y: float,
        text: str,
        *,
        font: str,
        size: float,
        tag: str | None = None,
    ) -> None:
        c.drawString(x, y, text)
        if tag:
            self._record(x, x + stringWidth(text, font, size), y, text, size, tag)

    def draw_right(
        self,
        c: canvas.Canvas,
        x_right: float,
        y: float,
        text: str,
        *,
        font: str,
        size: float,
        tag: str | None = None,
    ) -> None:
        c.drawRightString(x_right, y, text)
        if tag:
            w = stringWidth(text, font, size)
            self._record(x_right - w, x_right, y, text, size, tag)

    def mark_subspan(
        self,
        x: float,
        y: float,
        text: str,
        *,
        font: str,
        size: float,
        tag: str,
        tokens: tuple[int, int],
    ) -> None:
        """Record a truth span for an inclusive token slice of an already-drawn line."""
        toks = text.split()
        first, last = tokens
        sub = " ".join(toks[first : last + 1])
        prefix = (" ".join(toks[:first]) + " ") if first else ""
        x0 = x + stringWidth(prefix, font, size)
        self._record(x0, x0 + stringWidth(sub, font, size), y, sub, size, tag)


def capture_truth(
    pdf_path: str | Path, ledger: DrawLedger, *, x_tol: float = 0.75
) -> list[GroundTruthLink]:
    """Resolve every ledger span to per-line word rects; group spans by tag into links."""
    with pdfplumber.open(str(pdf_path)) as pdf:
        page_words = {
            i + 1: pg.extract_words(x_tolerance=1, y_tolerance=3) for i, pg in enumerate(pdf.pages)
        }

    by_tag: dict[str, tuple[int, list[Rect]]] = {}
    for s in ledger.spans:
        lo = s.baseline_top - 1.05 * s.size
        hi = s.baseline_top - 0.30 * s.size
        band = [
            w
            for w in page_words[s.page]
            if lo <= w["top"] <= hi and w["x0"] >= s.x0 - x_tol and w["x1"] <= s.x1 + x_tol
        ]
        expected = s.text.split()
        got = [w["text"] for w in band]
        if got != expected:
            raise TruthCaptureError(
                f"{s.tag} (page {s.page}, baseline_top={s.baseline_top:.2f}): "
                f"expected {expected}, captured {got}"
            )
        lines: dict[float, list[dict[str, Any]]] = {}
        for w in band:
            lines.setdefault(round(w["top"], 1), []).append(w)
        rects: list[Rect] = [
            (
                round(min(w["x0"] for w in ws), 2),
                round(min(w["top"] for w in ws), 2),
                round(max(w["x1"] for w in ws), 2),
                round(max(w["bottom"] for w in ws), 2),
            )
            for _, ws in sorted(lines.items())
        ]
        page, existing = by_tag.get(s.tag, (s.page, []))
        by_tag[s.tag] = (page, existing + rects)

    links: list[GroundTruthLink] = []
    for tag, (page, rects) in by_tag.items():
        rects.sort(key=lambda r: (r[1], r[0]))
        links.append(GroundTruthLink(pointer=tag, page=page, rects=rects))
    return links
