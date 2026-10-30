# File: apps/api/src/fidp_api/pipeline/runner.py
"""LangGraph Pipeline Runner with checkpointing and HITL gating."""

from typing import Any, LiteralString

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
from fidp_contracts.pipeline.state import PipelineState
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from sqlalchemy.orm import Session


def _route_after_hitl_gate(state: PipelineState) -> LiteralString:
    # The hitl_gate pauses execution when state.hitl is set
    return END


def build_pipeline_graph() -> Any:
    """Builds and compiles the StateGraph for document processing."""
    graph = StateGraph(PipelineState)

    # Register nodes
    graph.add_node("ingest", node_ingest)
    graph.add_node("geometry", node_geometry)
    graph.add_node("classify", node_classify)
    graph.add_node("extract", node_extract)
    graph.add_node("align", node_align)
    graph.add_node("validate", node_validate)
    graph.add_node("hitl_gate", node_hitl_gate)

    # Add edges
    graph.set_entry_point("ingest")
    graph.add_edge("ingest", "geometry")
    graph.add_edge("geometry", "classify")
    graph.add_edge("classify", "extract")
    graph.add_edge("extract", "align")
    graph.add_edge("align", "validate")
    graph.add_edge("validate", "hitl_gate")

    # HITL condition
    graph.add_conditional_edges(
        "hitl_gate",
        _route_after_hitl_gate,
        {END: END},
    )

    return graph


class PipelineRunner:
    """Orchestrates pipeline execution within an ambient context."""

    def __init__(self, checkpointer: Any | None = None) -> None:
        self.checkpointer = checkpointer or MemorySaver()
        # TODO Integrate PostgreSQL checkpointing
        self.graph = build_pipeline_graph().compile(
            checkpointer=self.checkpointer,
            interrupt_after=["hitl_gate"],
        )

    def run(
        self,
        state: PipelineState,
        session: Session,
        storage: Storage,
        providers: ProviderRegistry,
    ) -> PipelineState:
        ctx = PipelineContext(session=session, storage=storage, providers=providers)
        token = set_pipeline_context(ctx)

        config = {"configurable": {"thread_id": state.run_id}}
        try:
            result_dict = self.graph.invoke(state, config=config)
            if isinstance(result_dict, PipelineState):
                return result_dict
            return PipelineState.model_validate(result_dict)
        except Exception as exc:
            from fidp_contracts.errors import ErrorCode, make_error

            err = make_error(ErrorCode.INTERNAL, message=str(exc))
            state.error = err
            return state
        finally:
            reset_pipeline_context(token)
