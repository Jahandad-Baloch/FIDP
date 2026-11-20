"""Clone the visual layout of a real digital PDF into a brand-new, PII-free demo PDF.

Uses pdfplumber (MIT) + reportlab (BSD) already present in the fidp-eval workspace.

Usage:
    uv run --package fidp-eval python scripts/anonymize_pdf_template.py \
        --input private_statement.pdf \
        --rules rules.json \
        --output demo_statement.pdf
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

import pdfplumber
from reportlab.lib.colors import Color, black
from reportlab.pdfgen import canvas

_MONEY_TOKEN_RE = re.compile(r"^[\$\€\£\¥\(\-]*\d[\d,]*\.\d{2}[\)\-]*$")


def _to_rl_color(raw: Any, default: Color = black) -> Color:
    if raw is None:
        return default
    if isinstance(raw, int | float):
        v = max(0.0, min(1.0, float(raw)))
        return Color(v, v, v)
    if isinstance(raw, list | tuple):
        if len(raw) == 1:
            v = max(0.0, min(1.0, float(raw[0])))
            return Color(v, v, v)
        if len(raw) == 3:
            r, g, b = (max(0.0, min(1.0, float(x))) for x in raw)
            return Color(r, g, b)
        if len(raw) == 4:
            # Convert CMYK to approximate RGB
            c, m, y, k = (max(0.0, min(1.0, float(x))) for x in raw)
            r = (1.0 - c) * (1.0 - k)
            g = (1.0 - m) * (1.0 - k)
            b = (1.0 - y) * (1.0 - k)
            return Color(r, g, b)
    return default


def _pick_font(fontname: str | None) -> str:
    fn = (fontname or "").lower()
    is_bold = "bold" in fn or "black" in fn or "heavy" in fn or "semibold" in fn
    is_mono = "mono" in fn or "courier" in fn
    if is_mono:
        return "Courier-Bold" if is_bold else "Courier"
    return "Helvetica-Bold" if is_bold else "Helvetica"


def _group_into_segments(words: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group page words into lines and horizontal segments (preserving side-by-side columns)."""
    sorted_words = sorted(words, key=lambda w: (round(float(w["top"]), 1), float(w["x0"])))
    lines: list[list[dict[str, Any]]] = []
    for w in sorted_words:
        if not str(w.get("text", "")).strip():
            continue
        if not lines:
            lines.append([w])
            continue
        prev = lines[-1][-1]
        h = max(1.0, min(float(w["bottom"] - w["top"]), float(prev["bottom"] - prev["top"])))
        overlap = min(float(w["bottom"]), float(prev["bottom"])) - max(
            float(w["top"]), float(prev["top"])
        )
        if overlap >= 0.45 * h:
            lines[-1].append(w)
        else:
            lines.append([w])

    segments: list[list[dict[str, Any]]] = []
    for ln in lines:
        ln.sort(key=lambda w: float(w["x0"]))
        cur_seg = [ln[0]]
        for nxt in ln[1:]:
            prev_w = cur_seg[-1]
            size = max(float(prev_w.get("size") or 9.0), 6.0)
            if float(nxt["x0"]) - float(prev_w["x1"]) > 1.2 * size:
                segments.append(cur_seg)
                cur_seg = [nxt]
            else:
                cur_seg.append(nxt)
        segments.append(cur_seg)
    return segments


def _apply_rules(text: str, rules: dict[str, Any]) -> str:
    out = text
    for old, new in (rules.get("exact") or {}).items():
        if old in out:
            out = out.replace(old, new)
    for pattern, repl in (rules.get("regex") or {}).items():
        out = re.sub(pattern, repl, out)
    return out


def anonymize_pdf(input_pdf: Path, output_pdf: Path, rules: dict[str, Any]) -> None:
    title = str(rules.get("title") or "Synthetic Demo Financial Document")
    output_pdf.parent.mkdir(parents=True, exist_ok=True)

    with pdfplumber.open(input_pdf) as pdf:
        c = canvas.Canvas(str(output_pdf))
        c.setTitle(title)
        c.setAuthor("FIDP Demo Fixture")
        c.setCreator("FIDP Layout Anonymizer")
        c.setSubject("Sanitized realistic document fixture")

        for page in pdf.pages:
            pw = float(page.width)
            ph = float(page.height)
            c.setPageSize((pw, ph))

            # 1. Draw shaded boxes / table borders
            for rect in page.rects or []:
                rx = float(rect["x0"])
                ry = ph - float(rect["bottom"])
                rw = float(rect["x1"]) - rx
                rh = float(rect["bottom"]) - float(rect["top"])
                do_fill = 1 if rect.get("fill") else 0
                do_stroke = 1 if rect.get("stroke") else 0
                if not do_fill and not do_stroke:
                    continue
                if do_fill:
                    c.setFillColor(_to_rl_color(rect.get("non_stroking_color")))
                if do_stroke:
                    c.setStrokeColor(_to_rl_color(rect.get("stroking_color")))
                    c.setLineWidth(float(rect.get("linewidth") or 0.5))
                c.rect(rx, ry, rw, rh, stroke=do_stroke, fill=do_fill)

            # 2. Draw horizontal/vertical table rules
            for line in page.lines or []:
                c.setStrokeColor(_to_rl_color(line.get("stroking_color")))
                c.setLineWidth(float(line.get("linewidth") or 0.5))
                c.line(
                    float(line["x0"]),
                    ph - float(line["bottom"]),
                    float(line["x1"]),
                    ph - float(line["top"]),
                )

            # 3. Draw anonymized text segments at original coordinates
            words = page.extract_words(
                x_tolerance=1.5,
                y_tolerance=3.0,
                keep_blank_chars=False,
                extra_attrs=["fontname", "size", "non_stroking_color"],
            )
            for seg in _group_into_segments(words):
                orig_text = " ".join(str(w["text"]) for w in seg)
                new_text = _apply_rules(orig_text, rules)
                if not new_text.strip():
                    continue

                lead = seg[0]
                tail = seg[-1]
                size = max(5.0, min(36.0, float(lead.get("size") or 9.0)))
                font = _pick_font(lead.get("fontname"))
                color = _to_rl_color(lead.get("non_stroking_color"), black)

                c.setFont(font, size)
                c.setFillColor(color)
                baseline_y = ph - float(lead["bottom"]) + 0.15 * size

                # Right-align numeric/money segments at original x1 so columns stay crisp
                if len(seg) == 1 and _MONEY_TOKEN_RE.match(orig_text.strip()):
                    c.drawRightString(float(tail["x1"]), baseline_y, new_text)
                else:
                    c.drawString(float(lead["x0"]), baseline_y, new_text)

            c.showPage()

        c.save()

    # 4. Automated PII leak check on generated PDF
    forbidden = list((rules.get("exact") or {}).keys()) + list(rules.get("forbidden") or [])
    with pdfplumber.open(output_pdf) as out_pdf:
        full_text = "\n".join((p.extract_text() or "") for p in out_pdf.pages)
    leaked = [s for s in forbidden if s and s in full_text]
    if leaked:
        raise RuntimeError(f"PII leak detected in output PDF! Unreplaced strings: {leaked}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Clone layout into a sanitized demo PDF.")
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--rules", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    rules = json.loads(args.rules.read_text(encoding="utf-8"))
    anonymize_pdf(args.input, args.output, rules)
    print(f"Generated sanitized PDF -> {args.output} (0 PII leaks verified)")


def predefined() -> None:
    input_pdf = Path("extras/playground/Bank_Statement_Aug_2026_Uzma.pdf")
    rules_path = Path("extras/playground/rules.json")
    output_pdf = Path("extras/playground/Demo_Bank_Statement.pdf")
    rules = json.loads(rules_path.read_text(encoding="utf-8"))
    anonymize_pdf(input_pdf, output_pdf, rules)
    print(f"Generated sanitized PDF -> {output_pdf} (0 PII leaks verified)")


if __name__ == "__main__":
    # main()
    predefined()
