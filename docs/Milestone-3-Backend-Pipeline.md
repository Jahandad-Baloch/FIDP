### 1. Strategic Context & Current Position

Your verification confirms that **Milestone 1 (Scaffolding & Infrastructure)** and **Milestone 2 (Geometry & Alignment)** are officially closed:
* The 4-container stack (`postgres` [PG 17], `api`, `worker`, `web`) builds, passes health checks, and mounts persistent volumes.
* Contract drift prevention is automated (`json-schema-to-typescript` $\leftrightarrow$ Pydantic contracts).
* Core alignment and geometry algorithms operate purely with zero framework coupling.

The system is now ready for **Milestone 3: Backend Pipeline**.

```
                        MILESTONE 3 TARGET FLOW
                        
  [ Client / Test ]
         │
         │ 1. POST /api/v1/documents (PDF Stream)
         ▼
  ┌──────────────┐     2. Enqueue Job      ┌────────────────┐
  │ FastAPI App  │ ──────────────────────> │ Postgres Queue │
  └──────────────┘                         └────────────────┘
                                                   │
                                                   │ 3. SKIP LOCKED Claim
                                                   ▼
                                           ┌────────────────┐
                                           │ Worker Process │
                                           └────────────────┘
                                                   │
 ┌─────────────────────────────────────────────────┴──────────────────────────────────────────────────┐
 │ LangGraph Pipeline Execution (Thread = run_id)                                                     │
 │                                                                                                    │
 │ [ Ingest ] ──> [ Geometry ] ──> [ Classify ] ──> [ Extract ] ──> [ Align ] ──> [ Validate ]        │
 │                                                        │                                           │
 │                                                        ▼                                           │
 │                                              [ HITL Gate Check ]                                   │
 │                                                        │                                           │
 │                           Clean & Auto-Approve?        ├───────────── Needs Review?                │
 │                                    ▼                   ▼                                           │
 │                             ( status: approved )  ( status: waiting_human / needs_review )         │
 └────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

**M3 Exit Criterion:**  
A synthetic bank statement PDF goes from upload through the asynchronous queue and LangGraph pipeline to `needs_review` with exact provenance links and passing arithmetic checks stored in PostgreSQL.

---

### 2. Architectural Guardrails for Milestone 3

Before writing pipeline code, preserve these established architectural decisions:
1. **Core remains pure:** `fidp_core` must never import `langgraph`, `fastapi`, or `sqlalchemy`. Pipeline nodes call `fidp_core` functions through dependency injection.
2. **Lightweight graph state:** `PipelineState` stores only identifiers, small metadata, and status tokens (`source_artifact_id`, `layout_artifact_id`, `result_id`). Large indexes (`LayoutIndex`), raw PDF bytes, and full provenance maps are persisted in the database/artifacts volume, preventing checkpoint bloat.
3. **Multi-tenant scoping:** Every repository query must filter by `user_id` (**NFR-SEC-3**).
4. **Deterministic testability:** Implement a `FakeProvider` driven by ground-truth extraction before integrating real external LLM APIs, enabling fast, free, zero-network end-to-end tests.

---

### 3. Milestone 3 Concrete Execution Plan

#### Work Package 1: Persistence & Storage Foundation
*Objective: Replace dynamic table creation with versioned migrations and establish content-addressed artifact storage.*

1. **Task 1.1: Alembic Migration Setup**
   * Alembic is initalized in `apps/api`
   ```bash
   cd apps/api && uv run alembic init migrations
   ```
   * Configure `migrations/env.py` to point to `fidp_api.db.base.Base.metadata` and resolve `FIDP_DATABASE_URL`. Define `fidp_api.db.base.Base.metadata` is missing.
   * Generate initial migration `0001_initial_schema.py` for all 16 tables: `users`, `user_settings`, `provider_credentials`, `documents`, `runs`, `run_nodes`, `artifacts`, `results`, `corrections`, `jobs`, `llm_calls`, `audit_events`, `exports`, `webhook_endpoints`, `webhook_deliveries`, `eval_runs`.
2. **Task 1.2: Content-Addressed `Storage` Protocol**
   * Create `apps/api/src/fidp_api/storage.py`:
     * Define `Storage(Protocol)`: `put(user_id: str, content: bytes, ext: str) -> str`, `get(uri: str) -> bytes`, `delete(uri: str) -> None`.
     * Implement `LocalStorage`: Writes to `/data/artifacts/{user_id}/{sha256[:2]}/{sha256}.{ext}`.
3. **Task 1.3: Repository Layer for Documents & Artifacts**
   * Create `apps/api/src/fidp_api/db/repositories/`:
     * `DocumentRepository`: `create()`, `get_by_id()`, `get_by_sha256()`, `update_status()`.
     * `ArtifactRepository`: `create_artifact()`, `get_artifact()`.
     * `ResultRepository`: `create_version()`, `get_current()`.
   * **Verification:** Run a round-trip test that stores a dummy PDF, reads it back, asserts SHA-256 equivalence, and applies `alembic upgrade head` cleanly against PostgreSQL.

---

#### Work Package 2: Resilient Postgres Queue & Worker Engine
*Objective: Ensure background document execution survives crashes, timeouts, and concurrent workers.*

1. **Task 2.1: Implement PostgreSQL Heartbeat & Lease Reaper**
   * In `apps/api/src/fidp_api/db/queue.py`:
     * Update `claim()` to lock with lease duration (e.g., 60 seconds).
     * Connect background thread/interval in `worker.py` updating `JobRow.locked_at = utcnow()`.
     * Update `reclaim_stale()` to return abandoned jobs to `queued` if `attempts < max_attempts`, or transition to `failed` with error code `worker_timeout`.
2. **Task 2.2: Worker Dispatcher Loop**
   * In `apps/api/src/fidp_api/worker.py`:
     * Expand the worker loop to handle `JobKind.PROCESS_DOCUMENT`.
     * Instantiate `PipelineRunner` to execute the LangGraph run for the document.
     * Record execution metrics and mark jobs `succeeded` or `failed`.
3. **Task 2.3: Concurrency & Fault-Tolerance Tests**
   * Write `apps/api/tests/test_queue_resilience.py`:
     * Test 1: Spin up 3 concurrent worker threads pulling from 10 queued jobs $\rightarrow$ assert zero duplicate executions.
     * Test 2: Simulate process crash mid-job (`kill -9`) $\rightarrow$ assert reaper resets the job and the next worker picks it up.

---

#### Work Package 3: LLM Provider Layer & Fake Client
*Objective: Build pluggable model adapters with token accounting and bounded schema-validation retry.*

1. **Task 3.1: Implement `FakeProvider` (Deterministic Mock)**
   * Create `apps/api/src/fidp_api/providers/fake.py`:
     * Loads predefined JSON extraction corresponding to fixture documents.
     * Generates simulated token usage and latency.
     * Allows simulating transient network errors and invalid schema output to test pipeline retries.
2. **Task 3.2: Implement `OpenAICompatibleAdapter`**
   * Create `apps/api/src/fidp_api/providers/openai_compatible.py`:
     * Works with local servers (Ollama, vLLM, LM Studio) and official OpenAI endpoints.
     * Enforces JSON schema output (`response_format={"type": "json_object"}` or structured schema).
     * Normalizes errors into `ProviderCallError` (rate limit, refusal, timeout).
3. **Task 3.3: Bounded Schema-Validation Retry Loop**
   * Wrap completions in a retry validator (max 2 repair attempts per **FR-EXT-5**). If JSON does not validate against `EXTRACTION_MODELS[doc_type]`, pass validation errors back to the model for correction before failing the node.
4. **Task 3.4: Fernet Key Decryption Service**
   * Integrate `CredentialVault` into provider instantiation: worker decrypts provider key on demand; keys are purged from local variables immediately after the HTTP request.

---

#### Work Package 4: LangGraph Pipeline Orchestration
*Objective: Build the multi-stage document processing graph with checkpointer and human-in-the-loop interruption.*

```
                       LANGGRAPH RUNNER (Thread = run_id)
                       
 [ingest]   Validate PDF structure; check scanned vs native. Fail if image-only.
    │
 [geometry] Extract words, lines, segments; cluster columns; build LayoutIndex.
    │
 [classify] Heuristic header scan; fallback to LLM. Detects bank_statement / invoice.
    │
 [extract]  Execute LLM call (or FakeProvider); enforce Pydantic schema validation.
    │
  [align]   Execute align_document(); map items to rows; generate ProvenanceMap.
    │
 [validate] Run balance_chain, summary_totals, date chronology checks.
    │
[hitl_gate] Check HitlPolicy (unlinked?, confidence < threshold?, check failed?).
    ├──> Needs Review: Graph state pauses (waiting_human). Document -> needs_review.
    └──> Clean / Auto-Approve: Document -> approved.
```

1. **Task 4.1: Node Implementation (`apps/api/src/fidp_api/pipeline/nodes.py`)**
   * Implement each stage as a pure function accepting and updating `PipelineState`.
   * Store heavy artifacts immediately using `Storage`:
     * `geometry`: Saves `LayoutIndex` as JSON artifact $\rightarrow$ records `layout_artifact_id`.
     * `extract` & `align`: Saves `ExtractionResult` in the `results` table $\rightarrow$ records `result_id`.
2. **Task 4.2: Node Audit Decorator**
   * Wrap each node with an execution timer and state recorder:
     * Inserts/updates `RunNodeRow` (`started_at`, `ended_at`, `status`, `metrics`, `error`).
     * Emits Postgres `NOTIFY run_events, '{"type": "node_update", ...}'`.
3. **Task 4.3: Graph Compilation with Checkpointer**
   * Create `apps/api/src/fidp_api/pipeline/runner.py`:
     * Configure LangGraph `StateGraph(PipelineState)`.
     * Use `PostgresSaver` checkpointer keyed by `thread_id = run_id`.
     * Configure conditional edges after `hitl_gate` pausing on `waiting_human`.

---

#### Work Package 5: API Endpoints & Real-Time Event Streaming
*Objective: Provide the HTTP interface for document intake, detail queries, and Server-Sent Events.*

1. **Task 5.1: Document Intake Endpoints (`apps/api/src/fidp_api/routers/documents.py`)**
   * `POST /api/v1/documents`: Accepts file upload, computes SHA-256, deduplicates, saves PDF, creates database record, and enqueues background processing job.
   * `GET /api/v1/documents`: Paginated list supporting status/type filters.
   * `GET /api/v1/documents/{document_id}`: Full `DocumentDetail` view (status, run summary, result summary).
2. **Task 5.2: Result & Artifact Delivery (`apps/api/src/fidp_api/routers/results.py`)**
   * `GET /api/v1/documents/{document_id}/result`: Returns full `ExtractionResult` (extraction data, `field_meta`, `provenance`).
   * `GET /api/v1/artifacts/{artifact_id}/layout`: Serves gzipped, per-page `LayoutPageSlice` for lazy frontend rendering.
3. **Task 5.3: Real-Time SSE Pipeline Streaming (`apps/api/src/fidp_api/routers/events.py`)**
   * `GET /api/v1/runs/{run_id}/events`:
     * Subscribes to Postgres `LISTEN run_events`.
     * Streams `SseEnvelope` events (`run_status`, `node_update`, `document_status`).
     * Supports reconnection via `Last-Event-ID`.
4. **Task 5.4: Human Review Handshake (`apps/api/src/fidp_api/routers/runs.py`)**
   * `POST /api/v1/runs/{run_id}/resume`:
     * Accepts `HitlDecision` (`approve`, `edit_and_approve`, `rerun`).
     * Resumes the paused LangGraph runner.

---

### 4. Milestone 3 Verification Gate: The End-to-End Test

Milestone 3 is declared complete when the following end-to-end integration test passes against the running Docker stack:

```python
# apps/api/tests/test_m3_e2e.py
import time
from pathlib import Path
import pytest
import requests

FIXTURE_PDF = Path("fixtures/synthetic/scotiabank_clean.pdf")


def test_upload_to_needs_review_pipeline(api_client, auth_headers):
    # 1. Upload document
    with open(FIXTURE_PDF, "rb") as f:
        resp = api_client.post(
            "/api/v1/documents",
            files={"file": ("scotiabank_clean.pdf", f, "application/pdf")},
            data={"requested_type": "bank_statement"},
            headers=auth_headers,
        )
    assert resp.status_code == 201
    doc_id = resp.json()["document_id"]

    # 2. Poll until worker finishes processing
    deadline = time.time() + 45
    status = "queued"
    while time.time() < deadline:
        doc = api_client.get(f"/api/v1/documents/{doc_id}", headers=auth_headers).json()
        status = doc["record"]["status"]
        if status in ("needs_review", "approved", "failed"):
            break
        time.sleep(1)

    # 3. Assert M3 exit state
    assert status == "needs_review", f"Pipeline ended in unexpected status: {status}"

    # 4. Verify extraction, arithmetic checks, and provenance coverage
    res = api_client.get(f"/api/v1/documents/{doc_id}/result", headers=auth_headers).json()
    assert res["document_type"] == "bank_statement"
    assert len(res["extraction"]["transactions"]) > 0
    assert res["validation"]["passed"] is True

    # Provenance coverage target >= 95%
    links = res["provenance"]["links"]
    linked_count = sum(1 for l in links.values() if l["status"] in ("exact", "fuzzy", "derived"))
    coverage = linked_count / len(links)
    assert coverage >= 0.95, f"Coverage {coverage:.2%} fell below the 95% M3 threshold"
```

---

### 5. Immediate Action Plan

To begin Milestone 3 now, proceed in this exact sequence:

| Step | Action | Deliverable |
| :--- | :--- | :--- |
| **1** | Run `alembic init` in `apps/api` and generate migration `0001_initial_schema.py` | Versioned database schema replacing `create_all()` |
| **2** | Create `apps/api/src/fidp_api/storage.py` with `LocalStorage` | Local-volume content-addressed artifact writer |
| **3** | Create `apps/api/src/fidp_api/providers/fake.py` | Deterministic `FakeProvider` for testing the graph with zero API costs |
| **4** | Build `apps/api/src/fidp_api/pipeline/runner.py` with LangGraph | Graph engine executing `ingest` $\rightarrow$ `hitl_gate` |
| **5** | Wire `POST /api/v1/documents` and start the worker loop | Asynchronous background processing from upload to Postgres |