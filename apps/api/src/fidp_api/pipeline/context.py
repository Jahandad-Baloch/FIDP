# File: apps/api/src/fidp_api/pipeline/context.py
"""Execution context for pipeline nodes.

LangGraph executes nodes in a worker thread pool, so a ContextVar set on the
caller (worker) thread is not reliably visible inside node functions. Keep a
run-id-keyed, thread-safe registry as the source of truth and re-bind it into
the executing thread's ContextVar from the audit wrapper (same thread as the
node body).
"""

import threading
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from fidp_api.providers.base import ProviderRegistry
from fidp_api.storage import Storage
from sqlalchemy.orm import Session


@dataclass
class PipelineContext:
    session: Session
    storage: Storage
    providers: ProviderRegistry


_PIPELINE_CTX: ContextVar[PipelineContext | None] = ContextVar("pipeline_ctx", default=None)
_RUN_CTX: dict[str, PipelineContext] = {}
_RUN_CTX_LOCK = threading.Lock()


def set_pipeline_context(ctx: PipelineContext, run_id: str | None = None) -> Any:
    if run_id is not None:
        with _RUN_CTX_LOCK:
            _RUN_CTX[run_id] = ctx
    return _PIPELINE_CTX.set(ctx)


def reset_pipeline_context(token: Any, run_id: str | None = None) -> None:
    _PIPELINE_CTX.reset(token)
    if run_id is not None:
        with _RUN_CTX_LOCK:
            _RUN_CTX.pop(run_id, None)


def bind_pipeline_context(run_id: str) -> None:
    """Make the run's context available in the CURRENT (node) thread."""
    with _RUN_CTX_LOCK:
        ctx = _RUN_CTX.get(run_id)
    if ctx is not None:
        _PIPELINE_CTX.set(ctx)


def get_pipeline_context() -> PipelineContext:
    ctx = _PIPELINE_CTX.get()
    if ctx is None:
        raise RuntimeError("PipelineContext has not been set for the current thread/task.")
    return ctx
