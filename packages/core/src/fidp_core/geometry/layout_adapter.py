# packages/core/src/fidp_core/geometry/layout_adapter.py
"""GeometryIndex dictionary to LayoutIndex wire adapter (supports v1 & v2)."""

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
    WordRegion,
)


def _box(o: dict[str, Any]) -> tuple[float, float, float, float]:
    return (float(o["x0"]), float(o["top"]), float(o["x1"]), float(o["bottom"]))


def _box_from_seq(s: Any) -> tuple[float, float, float, float] | None:
    if not s or len(s) < 4:
        return None
    return (float(s[0]), float(s[1]), float(s[2]), float(s[3]))


def layout_from_geometry_dict(d: dict[str, Any], table_kind: str | None = None) -> LayoutIndex:
    """Convert GeometryIndex.to_dict() into a LayoutIndex wire model."""
    effective_kind = table_kind or d.get("table_kind") or "transactions"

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
            region=WordRegion(w.get("region", "other")),
            role=w.get("role"),
            ref=w.get("ref"),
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
            region=WordRegion(ln.get("region", "other")),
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
            rotation=p.get("rotation", 0),
            mediabox=tuple(p["mediabox"]),
            cropbox=tuple(p["cropbox"]),
        )
        for p in d["pages"]
    ]

    cols_data = d.get("columns") or {}

    # --- Column construction (v2 header-driven primary, v1 cluster fallback) ---
    columns: list[TableColumn] = []
    if "columns" in cols_data and isinstance(cols_data["columns"], list):
        # v2: Full column definitions present
        for c in cols_data["columns"]:
            role = c["role"]
            is_num = c.get(
                "numeric",
                role in {"withdrawn", "deposited", "balance", "amount", "qty", "unit_price"},
            )
            columns.append(
                TableColumn(
                    role=role,
                    label=c.get("label") or role.replace("_", " ").capitalize(),
                    x_anchor=c.get("anchor"),
                    align="right" if is_num else "left",
                    x0=c.get("x0"),
                    x1=c.get("x1"),
                    header_word_ids=c.get("header_word_ids", []),
                    implicit=c.get("implicit", False),
                )
            )
    else:
        # v1 fallback: reconstructed from roles and centers
        roles = cols_data.get("roles") or []
        centers = cols_data.get("centers") or []
        if effective_kind == "line_items":
            columns.append(TableColumn(role="desc", label="Description"))
            for r, c in zip(roles, centers, strict=False):
                columns.append(TableColumn(role=r, x_anchor=c, align="right"))
            if len(columns) == 1:
                columns.extend(
                    [
                        TableColumn(role="qty", align="right"),
                        TableColumn(role="unit_price", align="right"),
                        TableColumn(role="amount", align="right"),
                    ]
                )
        else:
            columns.extend([TableColumn(role="date"), TableColumn(role="desc")])
            for r, c in zip(roles, centers, strict=False):
                columns.append(TableColumn(role=r, x_anchor=c, align="right"))

    # --- Row and Cell construction ---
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
                    text=c["text"],
                    word_ids=c.get("word_ids", []),
                    rects=[tuple(x) for x in c.get("rects", [])],
                    bbox=_box_from_seq(c.get("bbox")),
                    empty=bool(c.get("empty", False)),
                )
                for k, c in r["cells"].items()
            },
            values=r["values"],  # Now safely supports None values
            checks=r.get("checks", {}),
            warnings=r.get("warnings", []),
        )
        for r in d["rows"]
    ]

    tables = (
        [
            Table(
                id="t0",
                kind=effective_kind,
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
            id=k["id"],
            page=k["page"],
            label=k["label"],
            label_norm=k["label_norm"],
            value=k["value"],
            label_word_ids=k.get("label_word_ids", []),
            value_word_ids=k.get("value_word_ids", []),
            rects=[tuple(x) for x in k.get("rects", [])],
        )
        for k in d.get("label_values", [])
    ]

    return LayoutIndex(
        version=d.get("version", 2),
        pages=pages,
        words=words,
        lines=lines,
        segments=segs,
        tables=tables,
        key_values=kvs,
        checks=d.get("checks", {}),
        params=d.get("params", {}),
    )
