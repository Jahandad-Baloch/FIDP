# apps/api/src/fidp_api/pipeline/runner.py
"""LangGraph pipeline execution runner with clean checkpointing and audit persistence."""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any, LiteralString, cast

from fidp_api.pipeline.context import (
    PipelineContext,
    reset_pipeline_context,
    set_pipeline_context,
)
from fidp_api.pipeline.nodes import (
    node_align,
    node_classify,
    node_extract,
    node_geometry,
    node_hitl_gate,
    node_ingest,
    node_validate,
)
from fidp_api.providers.base import ProviderRegistry
from fidp_api.storage import Storage
from fidp_contracts.errors import error_from_exception
from fidp_contracts.pipeline.state import PipelineState
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from sqlalchemy.orm import Session

logger = logging.getLogger("fidp_pipeline_runner")

__all__ = [
    "PipelineRunner",
    "build_pipeline_graph",
    "build_post_extract_graph",
    "build_postgres_checkpointer",
    "build_pre_extract_graph",
    "get_pipeline_runner",
]


@lru_cache(maxsize=1)
def _allowed_checkpoint_modules() -> tuple[tuple[str, str], ...]:
    """Dynamically discover all BaseModel and Enum classes in fidp_contracts."""
    import importlib
    import inspect
    import pkgutil
    from enum import Enum

    import fidp_contracts
    from pydantic import BaseModel

    allowed: set[tuple[str, str]] = set()
    prefix = f"{fidp_contracts.__name__}."

    for mod_info in pkgutil.walk_packages(fidp_contracts.__path__, prefix=prefix):
        # Skip test-only factories at runtime
        if mod_info.name == "fidp_contracts.testing" or mod_info.name.endswith(".testing"):
            continue
        mod = importlib.import_module(mod_info.name)
        for _, cls in inspect.getmembers(mod, inspect.isclass):
            if cls.__module__.startswith(prefix) and issubclass(cls, (BaseModel, Enum)):
                allowed.add((cls.__module__, cls.__name__))

    return tuple(sorted(allowed))


def _build_checkpoint_serde() -> Any:
    import inspect

    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    sig = inspect.signature(JsonPlusSerializer.__init__)
    if "allowed_msgpack_modules" in sig.parameters:
        return JsonPlusSerializer(allowed_msgpack_modules=list(_allowed_checkpoint_modules()))
    return JsonPlusSerializer()


def _route_after_hitl_gate(state: PipelineState) -> LiteralString:
    return END


def build_pipeline_graph() -> Any:
    """Builds and compiles the StateGraph for document processing matching catalog topology."""
    graph = StateGraph(PipelineState)
    graph.add_node("ingest", node_ingest)
    graph.add_node("geometry", node_geometry)
    graph.add_node("classify", node_classify)
    graph.add_node("extract", node_extract)
    graph.add_node("align", node_align)
    graph.add_node("validate", node_validate)
    graph.add_node("hitl_gate", node_hitl_gate)

    graph.set_entry_point("ingest")
    graph.add_edge("ingest", "geometry")
    graph.add_edge("geometry", "classify")
    graph.add_edge("classify", "extract")
    graph.add_edge("extract", "align")
    graph.add_edge("align", "validate")
    graph.add_edge("validate", "hitl_gate")
    graph.add_conditional_edges("hitl_gate", _route_after_hitl_gate, {END: END})
    return graph


def build_pre_extract_graph() -> Any:
    """Phase 1 graph for batch mode: ingest -> geometry -> classify -> END."""
    graph = StateGraph(PipelineState)
    graph.add_node("ingest", node_ingest)
    graph.add_node("geometry", node_geometry)
    graph.add_node("classify", node_classify)
    graph.set_entry_point("ingest")
    graph.add_edge("ingest", "geometry")
    graph.add_edge("geometry", "classify")
    graph.add_edge("classify", END)
    return graph


def build_post_extract_graph() -> Any:
    """Phase 2 graph for batch mode: align -> validate -> hitl_gate -> END."""
    graph = StateGraph(PipelineState)
    graph.add_node("align", node_align)
    graph.add_node("validate", node_validate)
    graph.add_node("hitl_gate", node_hitl_gate)
    graph.set_entry_point("align")
    graph.add_edge("align", "validate")
    graph.add_edge("validate", "hitl_gate")
    graph.add_conditional_edges("hitl_gate", _route_after_hitl_gate, {END: END})
    return graph


def build_postgres_checkpointer(database_url: str) -> BaseCheckpointSaver[Any]:
    """Constructs a persistent PostgresSaver if PostgreSQL is configured, with graceful fallback."""
    serde = _build_checkpoint_serde()
    try:
        import psycopg
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg.rows import dict_row

        conninfo = database_url.replace("postgresql+psycopg://", "postgresql://").replace(
            "postgresql+asyncpg://", "postgresql://"
        )
        conn: Any = psycopg.connect(
            conninfo,
            autocommit=True,
            row_factory=cast(Any, dict_row),
            prepare_threshold=0,
        )
        checkpointer = PostgresSaver(cast(Any, conn), serde=serde)
        checkpointer.setup()
        logger.info("LangGraph persistent PostgresSaver initialized.")
        return checkpointer
    except Exception as exc:
        logger.warning(
            f"PostgresSaver initialization skipped ({exc}); using in-memory checkpointing. "
            "Execution states are persisted in RunNodeRow."
        )
        return MemorySaver(serde=serde)


class PipelineRunner:
    """Orchestrates full, pre-extract, and post-extract pipeline execution."""

    def __init__(self, checkpointer: BaseCheckpointSaver[Any] | None = None) -> None:
        self.checkpointer = checkpointer or MemorySaver(serde=_build_checkpoint_serde())
        self.graph = build_pipeline_graph().compile(
            checkpointer=self.checkpointer,
            interrupt_after=["hitl_gate"],
        )
        self.pre_extract_graph = build_pre_extract_graph().compile()
        self.post_extract_graph = build_post_extract_graph().compile(
            checkpointer=self.checkpointer,
            interrupt_after=["hitl_gate"],
        )

    def _invoke_graph(
        self,
        compiled_graph: Any,
        state: PipelineState,
        session: Session,
        storage: Storage,
        providers: ProviderRegistry,
        thread_suffix: str = "",
    ) -> PipelineState:
        ctx = PipelineContext(session=session, storage=storage, providers=providers)
        token = set_pipeline_context(ctx, run_id=state.run_id)

        has_checkpointer = getattr(compiled_graph, "checkpointer", None) is not None
        config: dict[str, Any] = (
            {"configurable": {"thread_id": f"{state.run_id}{thread_suffix}"}}
            if has_checkpointer
            else {}
        )

        try:
            result_dict = compiled_graph.invoke(state, config=config)
            if isinstance(result_dict, PipelineState):
                return result_dict
            if not isinstance(result_dict, dict):
                return PipelineState.model_validate(result_dict)

            allowed = set(PipelineState.model_fields.keys())
            for f in PipelineState.model_fields.values():
                if f.alias:
                    allowed.add(f.alias)
            filtered = {k: v for k, v in result_dict.items() if k in allowed}

            if has_checkpointer:
                try:
                    snapshot = compiled_graph.get_state(config)
                    if snapshot and getattr(snapshot, "values", None):
                        candidate = PipelineState.model_validate(snapshot.values)
                        if candidate.hitl is not None or candidate.error is None:
                            return candidate
                except Exception:
                    pass

            return PipelineState.model_validate(filtered)

        except Exception as exc:
            if has_checkpointer:
                try:
                    snapshot = compiled_graph.get_state(config)
                    if snapshot and getattr(snapshot, "values", None):
                        paused = PipelineState.model_validate(snapshot.values)
                        if paused.hitl is not None:
                            return paused
                except Exception:
                    pass

            err = state.error or error_from_exception(exc)
            state.error = err
            return state

        finally:
            reset_pipeline_context(token, run_id=state.run_id)

    def run(
        self,
        state: PipelineState,
        session: Session,
        storage: Storage,
        providers: ProviderRegistry,
    ) -> PipelineState:
        return self._invoke_graph(self.graph, state, session, storage, providers)

    def run_pre_extract(
        self,
        state: PipelineState,
        session: Session,
        storage: Storage,
        providers: ProviderRegistry,
    ) -> PipelineState:
        return self._invoke_graph(self.pre_extract_graph, state, session, storage, providers)

    def run_post_extract(
        self,
        state: PipelineState,
        session: Session,
        storage: Storage,
        providers: ProviderRegistry,
    ) -> PipelineState:
        return self._invoke_graph(self.post_extract_graph, state, session, storage, providers)


_runner: PipelineRunner | None = None


def get_pipeline_runner(database_url: str | None = None) -> PipelineRunner:
    global _runner
    if _runner is None:
        if database_url and "postgresql" in database_url:
            checkpointer = build_postgres_checkpointer(database_url)
            _runner = PipelineRunner(checkpointer=checkpointer)
        else:
            _runner = PipelineRunner(checkpointer=MemorySaver(serde=_build_checkpoint_serde()))
    return _runner
