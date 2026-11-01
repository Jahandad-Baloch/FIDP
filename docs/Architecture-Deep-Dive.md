# FIDP System Architecture & Deep Dive

---

## 1. High-Level System Topology
```
    ┌────────────────────────────────────────┐
    │          fidp_web (Port 80)            │
    │  • React 18, Vite, Tailwind CSS        │
    │  • PdfViewport (pdfjs-dist)            │
    │  • Monaco JSON Editor (RFC 6901)       │
    │  • React Flow Pipeline Visualizer      │
    └───────────────────┬────────────────────┘
                        │ HTTP / SSE
                        ▼
    ┌────────────────────────────────────────┐
    │          fidp_api (Port 8000)          │
    │  • FastAPI REST Engine                 │
    │  • Fernet Credential Vault             │
    │  • Multi-Sheet Export Generator        │
    └──────────┬──────────────────┬──────────┘
               │                  │
  PostgreSQL   │                  │  Local / Object
(SKIP LOCKED)  │                  │  Storage
               ▼                  ▼
    ┌──────────────────┐  ┌──────────────────┐
    │  fidp_postgres   │  │  data/artifacts  │
    │   (Port 5432)    │  │  • PDFs, Layouts │
    └──────────┬───────┘  └─────────┬────────┘
               │                    │
               └──────────┬─────────┘
                          │ Task Claim
                          ▼
    ┌────────────────────────────────────────┐
    │              fidp_worker               │
    │  • Asynchronous Queue Processor        │
    │  • LangGraph StateGraph DAG Engine     │
    │  • Monotone Alignment (fidp_core)      │
    │  • Multi-Provider LLM Engine           │
    └────────────────────────────────────────┘
```

---

## 2. End-to-End Execution Flow
1. Intake: Upload PDF -> Store in LocalStorage -> Create DocumentRecord -> Enqueue Job
    │
    ▼
2. Worker Claim: SELECT ... FOR UPDATE SKIP LOCKED -> Dispatch to LangGraph Runner
    │
    ▼
Geometry: Extract Words & Lines via pdfplumber -> Cluster Columns -> Build LayoutIndex
    │
    ▼
Classify: Lexical & Structural Heuristic -> Auto-Select Document Type Profile
    │
    ▼
Extract: Formulate Prompt with Layout Lines -> Call LLM -> Schema Validation & Retry
    │
    ▼
Align: Monotone Sequence DP Matching -> Resolve Cell Rects -> ProvenanceMap
    │
    ▼
Validate: Arithmetic Checks (Totals, Math, Chronology) -> ValidationReport
    │
    ▼
HITL Gate:
    ├── Clean & Auto-Approve Enabled: DocumentStatus.APPROVED -> Export
    └── Discrepancies / Low Confidence: DocumentStatus.NEEDS_REVIEW -> Pause Graph
    │
    ▼
Review: Operator Triage -> Confirm Fields (C) -> Edit -> Save Version (HTTP 409 Guard)
    │
    ▼
Export: Generate Multi-Sheet Excel / CSV / JSON -> Persistent Artifact Download

---

## 3. Real-Time Event Streaming (SSE)

1. Real-time pipeline monitoring is decoupled from database polling via PostgreSQL `LISTEN` / `NOTIFY`:
Node status transitions call `_notify_node_event`, issuing:
   ```sql
   NOTIFY run_events, '{"type": "node_update", "run_id": "...", "node": {...}}';
   ```

2. The SSE router (apps/api/src/fidp_api/routers/events.py) holds an asynchronous connection to PostgreSQL listening to run_events.

3. Event envelopes (SseEnvelope) stream to apps/web/src/lib/usePipelineEvents.ts with Last-Event-ID reconnection tracking.

---

### Verification

Run linting and test suites to verify documentation and code consistency:
```bash
# 1. Run type checks and linters
uv run ruff check .
uv run mypy . --exclude-gitignore

# 2. Run all unit and integration tests
uv run pytest

# 3. Verify contracts synchronization
uv run python scripts/export_json_schema.py --check
```
