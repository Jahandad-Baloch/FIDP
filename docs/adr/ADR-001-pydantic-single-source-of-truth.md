
# ADR-001: Pydantic as Single Source of Truth for Database and Frontend Contracts

## Status
Accepted

## Context
FIDP requires end-to-end data integrity across four operational boundaries:
1. Python FastAPI HTTP schemas
2. PostgreSQL JSONB columns and relational models
3. LangGraph pipeline graph execution state
4. TypeScript web application (React, Monaco, React Flow)

Handwritten duplicate schemas across Python and TypeScript lead to contract drift, silent runtime crashes, and integration failures.

## Decision
We establish `fidp_contracts` as the **sole single source of truth** using Pydantic v2:
- All wire models subclass `fidp_contracts.common.Contract` with `extra="forbid"`.
- Automated export (`scripts/export_json_schema.py`) generates Draft-07 JSON Schema artifacts.
- `json-schema-to-typescript` translates the schema directly into `apps/web/src/lib/contracts.d.ts`.
- CI enforces `--check` to fail builds immediately on contract drift.

## Consequences
- **Positive:** Zero manual TypeScript typing; type mismatches fail before merging.
- **Positive:** Database models serialize directly to wire models using `model_dump(mode="json")`.
- **Negative:** Schema edits require running the schema export and type generation step.