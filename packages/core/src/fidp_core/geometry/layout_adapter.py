# FILE: packages/core/src/fidp_core/geometry/layout_adapter.py
"""GeometryIndex dictionary to LayoutIndex wire adapter (formerly adapters.py)."""

from typing import Any

from fidp_contracts.layout import (
    KeyValue,
    LayoutIndex,
    LayoutLine,
    LayoutPage,
    LayoutSegment,
    LayoutWord,
    Table,
    TableCell,
    TableColumn,
    TableRow,
)


def _box(o: dict[str, Any]) -> tuple[float, float, float, float]:
    return (o["x0"], o["top"], o["x1"], o["bottom"])


def layout_from_geometry_dict(d: dict[str, Any], table_kind: str = "transactions") -> LayoutIndex:
    """Convert GeometryIndex.to_dict() (geometry_index.py) into a LayoutIndex."""
    words = [
        LayoutWord(
            id=w["id"],
            page=w["page"],
            text=w["text"],
            norm=w["norm"],
            bbox=_box(w),
            size=w["size"],
            line=w["line"],
            seg=w["seg"],
            region=w["region"],
            role=w["role"],
            ref=w["row"],
        )
        for w in d["words"]
    ]
    lines = [
        LayoutLine(
            id=ln["id"],
            page=ln["page"],
            idx=ln["idx"],
            bbox=_box(ln),
            text=ln["text"],
            word_ids=ln["word_ids"],
            seg_ids=ln["seg_ids"],
            region=ln["region"],
        )
        for ln in d["lines"]
    ]
    segs = [
        LayoutSegment(
            id=s["id"],
            line=s["line"],
            text=s["text"],
            word_ids=s["word_ids"],
            bbox=tuple(s["bbox"]),
        )
        for s in d["segments"]
    ]
    pages = [
        LayoutPage(
            page=p["page"],
            width=p["width"],
            height=p["height"],
            rotation=p["rotation"],
            mediabox=tuple(p["mediabox"]),
            cropbox=tuple(p["cropbox"]),
        )
        for p in d["pages"]
    ]

    cols = d.get("columns") or {}
    roles = cols.get("roles") or []
    centers = cols.get("centers") or []
    columns = [TableColumn(role="date"), TableColumn(role="desc")] + [
        TableColumn(role=r, x_anchor=c, align="right") for r, c in zip(roles, centers, strict=True)
    ]
    rows = [
        TableRow(
            id=r["id"],
            page=r["page"],
            kind=r["kind"],
            line_ids=r["line_ids"],
            bbox=tuple(r["bbox"]),
            band=tuple(r["band"]),
            cells={
                k: TableCell(
                    text=c["text"], word_ids=c["word_ids"], rects=[tuple(x) for x in c["rects"]]
                )
                for k, c in r["cells"].items()
            },
            values=r["values"],
            checks=r["checks"],
            warnings=r["warnings"],
        )
        for r in d["rows"]
    ]
    tables = (
        [
            Table(
                id="t0",
                kind=table_kind,
                pages=sorted({r.page for r in rows}),
                columns=columns,
                rows=rows,
            )
        ]
        if rows
        else []
    )
    kvs = [
        KeyValue(
            id=f"kv{i}",
            page=k["page"],
            label=k["label"],
            label_norm=k["label_norm"],
            value=k["value"],
            label_word_ids=k["label_word_ids"],
            value_word_ids=k["value_word_ids"],
            rects=[tuple(x) for x in k["rects"]],
        )
        for i, k in enumerate(d["label_values"])
    ]
    return LayoutIndex(
        version=d.get("version", 1),
        pages=pages,
        words=words,
        lines=lines,
        segments=segs,
        tables=tables,
        key_values=kvs,
        checks=d.get("checks", {}),
        params=d.get("params", {}),
    )
