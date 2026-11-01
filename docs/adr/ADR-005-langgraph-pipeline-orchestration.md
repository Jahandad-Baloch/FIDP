# ADR-005: LangGraph Pipeline Orchestration with Explicit HITL Gate Interrupts

## Status
Accepted

## Context
Financial document extraction involves complex multi-stage DAGs: PDF intake $\rightarrow$ geometry $\rightarrow$ classification $\rightarrow$ LLM extraction $\rightarrow$ alignment $\rightarrow$ validation $\rightarrow$ human review. When confidence is low or validation fails, the pipeline must pause without blocking worker threads.

## Decision
We use LangGraph `StateGraph` for pipeline execution:
- Nodes read typed inputs and write strictly to their own output field (`PipelineState`).
- `hitl_gate` interrupts execution whenever review items exist or validation checks fail.
- Audit decorator (`@audit_node`) tracks timings, persists node state, and emits PostgreSQL `NOTIFY` events.

## Consequences
- **Positive:** Pipeline execution states are inspectable and resumable.
- **Positive:** Graph can pause indefinitely for human review without holding worker connections.