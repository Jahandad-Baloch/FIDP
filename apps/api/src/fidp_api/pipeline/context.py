# File: apps/api/src/fidp_api/pipeline/context.py
"""Execution context for pipeline nodes."""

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


def set_pipeline_context(ctx: PipelineContext) -> Any:
    return _PIPELINE_CTX.set(ctx)


def reset_pipeline_context(token: Any) -> None:
    _PIPELINE_CTX.reset(token)


def get_pipeline_context() -> PipelineContext:
    ctx = _PIPELINE_CTX.get()
    if ctx is None:
        raise RuntimeError("PipelineContext has not been set for the current thread/task.")
    return ctx
