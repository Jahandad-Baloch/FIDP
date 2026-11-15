# FILE: packages/core/src/fidp_core/pipeline_catalog.py
"""The default, code-defined pipeline graphs served to the dashboard and run by the worker."""

from itertools import pairwise

from fidp_contracts.catalog import PipelineDefinition, PipelineEdge, PipelineNodeDef
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.pipeline.kinds import NodeKind

_STAGES = [
    ("ingest", NodeKind.INGEST, "Ingest PDF"),
    ("geometry", NodeKind.GEOMETRY, "Geometry index"),
    ("classify", NodeKind.CLASSIFY, "Classify"),
    ("extract", NodeKind.EXTRACT, "LLM extraction"),
    ("align", NodeKind.ALIGN, "Align to PDF"),
    ("validate", NodeKind.VALIDATE, "Validate"),
    ("hitl_gate", NodeKind.HITL_GATE, "Human review"),
    ("export", NodeKind.EXPORT, "Export"),
]


def _build(pipeline_id: str, document_type: DocumentType) -> PipelineDefinition:
    nodes = [PipelineNodeDef(node_id=i, kind=k, label=lbl) for i, k, lbl in _STAGES]
    # Chain matches execution graph: ingest -> geometry -> classify -> extract -> align -> validate
    chain = [(a[0], b[0]) for a, b in pairwise(_STAGES[:6])]
    edges = [PipelineEdge(source=s, target=t) for s, t in chain]
    edges += [
        PipelineEdge(source="validate", target="hitl_gate", condition="needs_review"),
        PipelineEdge(source="validate", target="export", condition="clean"),
        PipelineEdge(source="hitl_gate", target="export", condition="approved"),
        PipelineEdge(source="hitl_gate", target="extract", condition="rerun"),
    ]
    return PipelineDefinition(id=pipeline_id, document_type=document_type, nodes=nodes, edges=edges)


DEFAULT_PIPELINES: dict[str, PipelineDefinition] = {
    p.id: p
    for p in (
        _build("bank_statement.default", DocumentType.BANK_STATEMENT),
        _build("invoice.default", DocumentType.INVOICE),
    )
}
