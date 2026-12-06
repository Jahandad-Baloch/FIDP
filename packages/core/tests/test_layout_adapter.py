# FILE: packages/core/tests/test_layout_adapter.py
import json
from pathlib import Path

from fidp_contracts.layout import LayoutIndex
from fidp_core.geometry.layout_adapter import layout_from_geometry_dict

FIX = Path(__file__).parent / "fixtures"


def test_layout_adapter_on_geometry_index_output() -> None:
    d = json.loads((FIX / "synthetic_index.json").read_text())
    ix = layout_from_geometry_dict(d)
    assert len(ix.pages) == 2 and len(ix.tables) == 1
    t = ix.tables[0]
    assert len(t.rows) == 24 and t.pages == [1, 2]
    assert [c.role for c in t.columns] == ["date", "desc", "withdrawn", "deposited", "balance"]
    assert any(k.label_norm.startswith("minus total withdrawals") for k in ix.key_values)
    # lossless round trip through JSON
    assert LayoutIndex.model_validate_json(ix.model_dump_json()) == ix
    # every referenced word id exists
    ids = {w.id for w in ix.words}
    assert all(wid in ids for r in t.rows for c in r.cells.values() for wid in c.word_ids)
