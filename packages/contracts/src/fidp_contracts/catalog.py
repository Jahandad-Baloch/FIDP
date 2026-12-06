# FILE: packages/contracts/src/fidp_contracts/catalog.py
"""Static, code-defined catalog served read-only to the frontend."""

from typing import Literal

from pydantic import model_validator

from .common import Contract
from .doctypes.base import DocumentType
from .pipeline.kinds import NodeKind
from .settings import LlmProvider


class ModelCatalogEntry(Contract):
    provider: LlmProvider
    model: str
    display_name: str
    supports_structured_output: bool = True
    supports_native_pdf: bool = False
    local: bool = False
    max_context_tokens: int | None = None
    input_cost_per_mtok: float | None = None
    output_cost_per_mtok: float | None = None
    cached_input_cost_per_mtok: float | None = None


class PipelineNodeDef(Contract):
    node_id: str
    kind: NodeKind
    label: str


class PipelineEdge(Contract):
    source: str
    target: str
    condition: str | None = None  # e.g. "needs_review"


class PipelineDefinition(Contract):
    """Static graph shape. Runtime status lives in PipelineRun."""

    id: str
    document_type: DocumentType | Literal["any"]
    nodes: list[PipelineNodeDef]
    edges: list[PipelineEdge]

    @model_validator(mode="after")
    def _edges_reference_nodes(self) -> "PipelineDefinition":
        ids = [n.node_id for n in self.nodes]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate node_id in pipeline definition")
        for e in self.edges:
            if e.source not in ids or e.target not in ids:
                raise ValueError(f"edge {e.source}->{e.target} references an unknown node")
        return self
