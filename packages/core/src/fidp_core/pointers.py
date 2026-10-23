# FILE: packages/core/src/fidp_core/pointers.py
"""RFC 6901 JSON Pointer helpers shared by the aligner and the evaluation harness."""

from collections.abc import Iterator
from typing import Any


def escape(segment: str) -> str:
    """Escape one object key for use inside a pointer."""
    return segment.replace("~", "~0").replace("/", "~1")


def unescape(segment: str) -> str:
    """Inverse of `escape`."""
    return segment.replace("~1", "/").replace("~0", "~")


def get_ptr(doc: Any, pointer: str) -> Any:
    """Resolve `pointer` against `doc`; return None when any segment is missing."""
    cur = doc
    for raw in pointer.split("/")[1:]:
        seg = unescape(raw)
        try:
            cur = cur[int(seg)] if isinstance(cur, list) else cur[seg]
        except (KeyError, IndexError, ValueError, TypeError):
            return None
    return cur


def iter_leaves(doc: Any, base: str = "") -> Iterator[str]:
    """Yield the pointer of every non-null scalar leaf of `doc`."""
    if isinstance(doc, dict):
        for key, value in doc.items():
            yield from iter_leaves(value, f"{base}/{escape(str(key))}")
    elif isinstance(doc, list):
        for i, value in enumerate(doc):
            yield from iter_leaves(value, f"{base}/{i}")
    elif doc is not None:
        yield base
