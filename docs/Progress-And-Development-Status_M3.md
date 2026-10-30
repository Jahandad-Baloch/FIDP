# Project Progress & Development Status Report

**Project:** Financial Intelligent Document Processing (FIDP)  
**Release Target:** v1.0 (Open-Core Self-Hosted Edition)  
**Status Date:** Late October 2026  
**Current Phase:** Transitioning from Milestone 3 Completion to Milestone 4 (Frontend Core Workspace)

---

### 1. Executive Summary

FIDP is an open-core, self-hosted web application that extracts structured, schema-validated JSON from native financial PDFs (starting with bank statements and invoices) and establishes deterministic, word-level bidirectional provenance links back to source PDF coordinates.

Development has successfully completed:
1. **Milestone 1 (Contracts, Scaffolding & Container Stack):** Pydantic v2 schemas, automated JSON Schema and TypeScript generation, strict type-checking, multi-stage Docker builds, CI workflows, and a healthy 4-container Docker Compose stack running PostgreSQL 17.
2. **Milestone 2 (Geometry Index & Alignment Engine):** Word/line/segment layout extraction via `pdfplumber`, dynamic column role clustering, DP-based sequence row alignment, pointer-keyed provenance mapping, and deterministic validation (bank statements and invoices).
3. **Milestone 3 (Backend Pipeline Execution):** Multi-stage background processing via LangGraph (`ingest` $\rightarrow$ `geometry` $\rightarrow$ `classify` $\rightarrow$ `extract` $\rightarrow$ `align` $\rightarrow$ `validate` $\rightarrow$ `hitl_gate`), PostgreSQL `FOR UPDATE SKIP LOCKED` resilient work queue with lease heartbeats and crash reapers, content-addressed artifact storage (`LocalStorage`), self-healing schema retry loops, Server-Sent Events (SSE) streaming, and human-in-the-loop review pause gates.

**Milestone 3 Exit Criterion Verified:**  
An automated end-to-end integration test (`apps/api/tests/test_m3_e2e.py`) verified that a synthetic bank statement PDF successfully ingested through `POST /api/v1/documents`, processed through the LangGraph background worker, paused at `needs_review`, achieved passing arithmetic checks, and generated $\ge 95\%$ deterministic word-level provenance coverage.

---

### 2. Milestone Progress Overview

| Milestone | Scope / Target | Status | Verification & Evidence |
| :--- | :--- | :--- | :--- |
| **M1: Contracts & Scaffolding** | Pydantic wire contracts, OpenAPI export, TypeScript types, Docker Compose, CI workflows. | **100% COMPLETE** | Multi-container stack boots cleanly. Health probes return HTTP 200 `status: ok`. Zero contract drift (`json2ts` parity). |
| **M2: Geometry & Alignment** | Layout indexing, table reconstruction, column assignment, monotonic aligner, provenance map. | **100% COMPLETE** | Test suites pass in `eval/tests/test_geometry_index.py` and `eval/tests/test_aligner_e2e.py`. Bank statement and invoice arithmetic checks pass. |
| **M3: Backend Pipeline** | Asynchronous intake, queue worker, LangGraph pipeline, SSE streaming, HITL gate. | **100% COMPLETE** | All 86 test cases in `apps/api/tests/` and workspace pass in 2.32s. End-to-end M3 verification gate passed and pushed to branch `feature/containers`. |
| **M4: Frontend Core** | PDF/JSON split workspace, synchronized selection bus, inline corrections, manual links. | **READY FOR EXECUTION** | Client state models (`types.ts`), selection reducer (`selection.ts`), review mirror (`review.ts`), and pointer remapping (`rekey.ts`) implemented in `apps/web`. Next: PDF viewer component with canvas highlight overlays and Monaco JSON editor. |
| **M5: Queue & Admin Pages** | Queue manager, settings/credentials vault, React Flow pipeline DAG visualizer. | Planned | React Flow DAG generator (`flowGraph.ts`) and Zod validation forms (`schemas.ts`) ready in `apps/web`. |
| **M6: Invoice Plugin Parity** | Multi-layout invoice processing and validation. | Core Logic Ready | Layout profile, entity bindings, and arithmetic check suite (`invoice_totals`, `line_item_math`, `invoice_dates`) implemented. |
| **M7: Evaluation & Hardening** | Ground-truth benchmark harness, synthetic generator, README demo GIF, Upwork packages. | Scaffolding in place | Synthetic statement generator and evaluation data contracts exist in `eval/` and `fidp_contracts/evaluation.py`. |

---

### 3. Recent Engineering Accomplishments (Milestone 3 Execution)

1. **PostgreSQL Resilient Work Queue Engine (`fidp_api/db/queue.py` & `worker.py`):**
   * Implemented atomic job acquisition using PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED` with lease timeout limits.
   * Built background `HeartbeatThread` maintaining active worker locks every 10 seconds.
   * Implemented `reclaim_stale()` reaper that recovers dead-worker jobs, immediately re-queueing runnable work while transitioning jobs exceeding `max_attempts` to `failed` with code `worker_timeout`.
   * Verified concurrent multi-worker safety with zero duplicate claims in `test_queue_resilience.py`.

2. **LangGraph Pipeline Runner with Checkpointing & HITL Gate (`fidp_api/pipeline/`):**
   * Implemented the complete 7-stage processing DAG: `ingest` $\rightarrow$ `geometry` $\rightarrow$ `classify` $\rightarrow$ `extract` $\rightarrow$ `align` $\rightarrow$ `validate` $\rightarrow$ `hitl_gate`.
   * Enforced lightweight state representation in LangGraph channels, persisting heavy artifacts (`LayoutIndex` and `ExtractionResult`) to disk and PostgreSQL tables.
   * Configured HITL pause gate: if review policies are met (low confidence, arithmetic discrepancies, unlinked entities), execution pauses on `waiting_human` and transitions document status to `needs_review`.
   * Added `audit_node` decorator handling timing, database audit logging (`RunNodeRow`), and Postgres `NOTIFY run_events` emission.

3. **Content-Addressed Artifact Storage & Multi-Tenant Scoping:**
   * Built `LocalStorage` implementing `Storage` protocol, writing content-addressed files partitioned by `{user_id}/{sha256[:2]}/{sha256}.{ext}`.
   * Built path-traversal guards and decoupled storage initialization from module import time, enabling tests to run in isolated user spaces.
   * Enforced strict multi-tenant query isolation (`user_id` filtering) across `DocumentRepository`, `ArtifactRepository`, and `ResultRepository`.

4. **Zero-Defect Codebase Quality & Type Safety:**
   * Resolved all circular import dependencies between API routers, route dependencies, and database session engines.
   * Configured covariant generic parameters (`PayloadT_co`, `DocTypeT_co`) on `ExtractionResult` and established `AnyResult` as the discriminated union across models and database mappers.
   * Full workspace compilation check:
     * `uv run ruff check` $\rightarrow$ Clean (0 warnings).
     * `uv run lint-imports` $\rightarrow$ Clean (strict layering: `api/eval` $\rightarrow$ `core` $\rightarrow$ `contracts` maintained).
     * `uv run mypy . --exclude-gitignore` $\rightarrow$ Success: 0 issues across 106 source files.
     * `uv run pytest` $\rightarrow$ **86/86 passed** in 2.32s.

---

### 4. Technical Debt & Blocker Status

* **Database host resolution between Docker & Host machine:** Resolved. Local environment uses `localhost:5432` with automatic container port forwarding, while tests use fallback isolation.
* **Foreign key insertion sequencing in `POST /api/v1/documents`:** Resolved. `DocumentRow` is inserted and flushed first before child artifacts or queue jobs are registered.
* **LangGraph optional state access in nodes:** Resolved. Prerequisite output assertions added to prevent silent execution cascade on failure.

---

### 5. Immediate Next Steps (Milestone 4: Frontend Core Workspace)

With the asynchronous backend pipeline operational and tested end-to-end, the immediate priority is **Milestone 4: Frontend Core Workspace** in `apps/web`.

```
                    MILESTONE 4 FRONTEND WORKSPACE ARCHITECTURE

 ┌───────────────────────────────────────┬────────────────────────────────────────┐
 │            PDF Viewer Pane            │           JSON Editor Pane             │
 │                                       │                                        │
 │  • Canvas text layer with bboxes      │  • Monaco JSON editor                  │
 │  • Provenance highlight overlays      │  • Synchronized cursor & gutter badges │
 │  • Word selection & drag linking      │  • In-place edits & schema validation  │
 └───────────────────────────────────┬───┴────────────────────────────────────────┘
                                     │
                                     ▼
                    ┌─────────────────────────────────┐
                    │ Cross-Pane Selection Bus        │
                    │ (selection.ts + provenance.ts)  │
                    │   - Origin tracking             │
                    │   - Cycle index for ambiguities │
                    │   - Hover & pulse synchronization│
                    └─────────────────────────────────┘
```

#### Step-by-Step Execution Plan:

| Step | Target Component | File / Area | Deliverable |
| :--- | :--- | :--- | :--- |
| **1** | **Synchronized Selection Store Integration** | `apps/web/src/lib/selection.ts` | Connect Zustand store to manage cross-pane selection without feedback loops (`origin` guard). |
| **2** | **PDF Viewer & Canvas Highlight Layer** | `apps/web/src/components/PdfViewer.tsx` | Render source PDF using `pdfjs-dist`; overlay SVG/Canvas bounding rects from `LayoutPageSlice` with confidence color codes (exact: green, fuzzy: amber, ambiguous: purple). |
| **3** | **Monaco JSON Editor & Pointer Indexer** | `apps/web/src/components/JsonEditor.tsx` | Embed Monaco Editor for extraction viewing; map line/column offsets to RFC 6901 JSON pointers using `json-source-map`. |
| **4** | **Pointer Rekeying on Array Mutations** | `apps/web/src/lib/rekey.ts` | Remap `field_meta`, `provenance`, and `dirtyPointers` when table rows or transactions are inserted, removed, or moved. |
| **5** | **Review Queue Sidebar** | `apps/web/src/components/ReviewQueue.tsx` | Render pending review items using client-side `review.ts`, allowing reviewers to jump to field, confirm value, or inspect ambiguity candidates. |
| **6** | **Save & Re-alignment Handshake** | `apps/web/src/lib/api.ts` | Connect `POST /api/v1/documents/{id}/result` (optimistic concurrency version save) and `POST /api/v1/runs/{id}/resume`. |