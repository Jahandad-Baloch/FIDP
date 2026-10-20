# FILE: packages/contracts/src/fidp_contracts/common.py
"""Shared primitives and wire invariants for all FIDP contracts."""

import re
import uuid
from datetime import UTC, datetime  # UP017; use datetime.now(UTC) in utcnow()
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints


class Contract(BaseModel):
    """Base for all wire models. Unknown keys are rejected so schema drift fails loudly."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


# RFC 6901 JSON Pointer. "" is the document root.
JsonPointer = Annotated[str, StringConstraints(pattern=r"^(?:/(?:[^/~]|~[01])*)*$")]
NodeId = Annotated[str, StringConstraints(pattern=r"^n_[0-9a-f]{8,}$")]
Confidence = Annotated[float, Field(ge=0.0, le=1.0)]
CurrencyCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]


def _check_rect(r: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    x0, top, x1, bottom = r
    if x0 > x1 or top > bottom:
        raise ValueError(f"rect must satisfy x0<=x1 and top<=bottom, got {r}")
    return r


# [x0, top, x1, bottom] in canonical page space: PDF points, origin top-left, y down, unrotated.
Rect = Annotated[tuple[float, float, float, float], AfterValidator(_check_rect)]


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def new_node_id() -> str:
    """Stable identity for an addressable JSON node (survives insert/delete/reorder)."""
    return f"n_{uuid.uuid4().hex[:10]}"


def utcnow() -> datetime:
    return datetime.now(UTC)


def pointer_matches(pattern: str, pointer: str) -> bool:
    """Match a pointer against a pattern where `*` stands for one array index/key segment.
    '/transactions/*/withdrawal' matches '/transactions/12/withdrawal'."""
    rx = (
        "^"
        + "/".join("[^/]+" if seg == "*" else re.escape(seg) for seg in pattern.split("/"))
        + "$"
    )
    return re.match(rx, pointer) is not None


class ApiError(Contract):
    code: str  # machine-readable, e.g. "version_conflict"
    message: str
    details: dict[str, Any] | None = None
    retryable: bool = False
    trace_id: str | None = None


class Paged[T](Contract):
    items: list[T]
    total: int | None = None
    next_cursor: str | None = None
