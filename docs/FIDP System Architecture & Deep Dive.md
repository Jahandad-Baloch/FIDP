# FIDP System Architecture & Deep Dive

## 1. Architectural Principles & Package Layering

FIDP is structured as a strict, acyclic monorepo enforced in CI by `import-linter` (`uv run lint-imports`):

```text
  apps/web (React / TS)
       ▲  (generated contracts.d.ts via JSON Schema)
  packages/contracts (fidp_contracts)  ◄── zero internal imports
       ▲
  packages/core (fidp_core)            ◄── imports fidp_contracts only
       ▲
  apps/api (fidp_api)                  ◄── imports fidp_core + fidp_contracts
```

### Core Architectural Decisions (ADRs)
1. **Pydantic Single Source of Truth (ADR-001):** Every wire and JSONB model inherits from `fidp_contracts.common.Contract` (`ConfigDict(extra="forbid", populate_by_name=True)`). `scripts/export_json_schema.py` exports `$defs` to `build/contracts.schema.json`, and `json-schema-to-typescript` generates `apps/web/src/lib/contracts.d.ts`.
2. **Post-Hoc Deterministic Alignment (ADR-002):** LLMs never predict bounding boxes. LLMs extract structured JSON (+ optional line-ID evidence); `fidp_core.aligner` deterministically aligns extracted fields back to `LayoutIndex` coordinates.
3. **Decoupled Provenance Sidecars (ADR-003):** `ExtractionResult` keeps domain payloads clean in `extraction` while storing `node_ids`, `field_meta`, `provenance` (`ProvenanceMap`), `validation`, and `corrections` as pointer-keyed sidecars.
4. **PostgreSQL Work Queue (ADR-004):** Background execution uses PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED` with lease heartbeats, monotonic `fence_token` split-brain protection, and clean `reschedule()` support for batch polling.
5. **LangGraph Orchestration (ADR-005):** The processing graph is defined with `StateGraph(PipelineState)` and compiled with `PostgresSaver` checkpointing (interrupting after `hitl_gate`).
6. **Server-Side Encryption & Optimistic Concurrency (ADR-006 / ADR-007):** Provider API keys are Fernet-encrypted at rest via `CredentialVault` and never returned by APIs. Reviewer saves require `base_version` matching, returning structured HTTP `409` (`version_conflict`) on stale writes and HTTP `422` (`schema_invalid`) on invalid JSON.

---

## 2. Document Processing Pipelines (`realtime` vs. `batch`)

`PipelineRunner` (`apps/api/src/fidp_api/pipeline/runner.py`) compiles three LangGraph topologies over `PipelineState`:

### 2.1 Standard Realtime Graph (`build_pipeline_graph`)
```text
ingest ─► geometry ─► classify ─► extract ─► align ─► validate ─► hitl_gate ─► [interrupt / END]
```

### 2.2 Dual-Phase Batch Graph (`build_pre_extract_graph` & `build_post_extract_graph`)
For bulk imports (`processing_mode = "batch"`, supported for `openai`, `anthropic`, and `google`), FIDP splits execution to leverage provider Batch APIs (~50% cost discount):

```text
[Upload: processing_mode="batch"]
      │
      ▼
ProcessDocumentJob ──► pre_extract_graph (ingest ─► geometry ─► classify)
                              │
                              ▼ (stores ArtifactKind.EVIDENCE_TEXT)
                       ProviderBatchRow (status="collecting")
                              │
                              ▼ (30s debounce or >= 20 docs)
                       BatchSubmitJob ──► BatchProviderClient.submit_batch()
                                                │ (OpenAI /v1/batches, Anthropic /v1/messages/batches, Google)
                                                ▼
                       PollProviderBatchJob ◄───┘ (status="in_progress" -> queue.reschedule(+60s), no attempt penalty)
                              │
                              ▼ (status="completed")
                       Parse & Validate items ──[malformed?]──► single-item realtime repair fallback
                              │
                              ▼ (compute_cost * 0.5 -> LlmCallRow)
                       post_extract_graph (align ─► validate ─► hitl_gate)
                              │
                              ▼
                       ResultUpdatedEvent + DocumentStatusEvent (SSE)
```

### 2.3 Node Responsibilities
| Node | Package / Module | Responsibility |
| --- | --- | --- |
| `ingest` | `fidp_api.pipeline.nodes` | Validates PDF magic bytes/size, checks cancellation, transitions document to `processing`. |
| `geometry` | `fidp_core.geometry` | `GeometryIndex.build()` extracts upright words, lines, segments, header-driven table columns/rows, and key-value pairs; adapts to `LayoutIndex` v2 artifact. |
| `classify` | `fidp_api.pipeline.nodes` | Resolves `auto` document type (`bank_statement` / `invoice`) via stratified word corpus heuristics. |
| `extract` | `fidp_api.pipeline.nodes` + `prompts.py` | Formats line-marked evidence (`build_evidence_text`), calls provider adapter with bounded schema self-repair (`extract_with_schema_retry`), and logs `LlmCallRecord` (both `success` and `error`). |
| `align` | `fidp_core.aligner` | Runs monotone DP sequence alignment for arrays (`transactions`, `line_items`) and context-scored scalar search, assigning stable `node_id`s (`n_*`) and `LinkStatus` (`exact`, `fuzzy`, `ambiguous`, `derived`, `unlinked`). |
| `validate` | `fidp_core.validation` + `review.py` | Runs deterministic arithmetic/chronology checks, builds `DocumentInfo`, computes `ReviewItem`s against `HitlPolicy`, locks `DocumentRow`, and persists immutable `ResultRow` (`version + 1`). |
| `hitl_gate` | `fidp_api.pipeline.nodes` | Evaluates `needs_review`; emits `HitlInterrupt` (`waiting_human` / `needs_review`) or auto-approves (`approved`). |

---

## 3. Database Schema & Storage Architecture

All SQLAlchemy models in `apps/api/src/fidp_api/db/models.py` use `JSONType` (`JSON` / `JSONB`) and `UtcDateTime` from `db/base.py`, ensuring identical behavior on PostgreSQL 17 and the SQLite test suite.

### Relational Tables
- **Identity & Settings:** `users` (`user_id`, `email`, `org_id`, `role`, `password_hash`, `active`), `user_settings` (`llm`, `hitl`, `ui` JSONB), `provider_credentials` (`org_id`, Fernet `encrypted_key`, `last4`).
- **Operational Pipeline:** `documents` (`org_id`, `processing_mode`, `status`, `current_run_id`, `current_result_id`, `review_summary`), `runs`, `run_nodes` (per-node status/attempt/metrics/trace_id), `artifacts`, `results` (`UniqueConstraint(document_id, version)`), `corrections` (append-only edit audit).
- **Queue, Batch & Health:** `jobs` (`SKIP LOCKED`, `fence_token`, `attempts`, `run_after`), `provider_batches` (`pbat_*` tracking `document_runs`, external `provider_batch_id`, input/output artifact URIs), `worker_heartbeats` (`worker_id`, `last_seen_at`, `active_job_id`).
- **Telemetry, Compliance & Exports:** `llm_calls` (success & error records, token usage, reasoning text, cost, `trace_id`/`span_id`), `audit_events` (`login`, `settings_change`, `credential_created`, `approval`, `correction`, `export`), `exports`, `webhook_endpoints`, `webhook_deliveries`, `eval_runs`.
- **LangGraph Checkpointer:** `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations` (initialized at worker startup before any job transaction begins to prevent `CREATE INDEX CONCURRENTLY` lock contention).

### Content-Addressed Artifact Storage
`LocalStorage` (`apps/api/src/fidp_api/storage.py`) writes immutable artifacts atomically via temp-file rename to `{storage_dir}/{user_id}/{sha256[:2]}/{sha256}.{ext}` with path-traversal guards.

---

## 4. Security, RBAC & Multi-Tenant Isolation

- **Authentication:**
  - `FIDP_AUTH_MODE="local"` (default dev mode) falls back to `usr_admin_default` when unauthenticated, while still supporting explicit login.
  - `FIDP_AUTH_MODE="token"` enforces strict startup validation (`FIDP_JWT_SECRET` and `FIDP_MASTER_KEY` must be set and not equal to `DEV_DEFAULT_MASTER_KEY`), verifies `scrypt` password hashes (`hashlib.scrypt` with 16-byte random salt + `hmac.compare_digest`), and accepts credentials from either `Authorization: Bearer <token>` or the `HttpOnly; SameSite=Lax` `fidp_session` cookie (allowing native `EventSource` and `PDF.js` requests to authenticate seamlessly).
- **Tenancy Scope (`get_tenant_scope` & `tenant_filter`):**
  - If `UserProfile.org_id` is set, operational resources (`documents`, `runs`, `results`, `artifacts`, `exports`, `provider_credentials`, `provider_batches`) are shared across all users in that `org_id`.
  - If `org_id` is `None`, resources are strictly isolated to `(user_id, org_id IS NULL)`.
  - `UserSettingsRow` (and UI preferences) remain per `user_id`.
- **Role Matrix (`require_role`):**
  - `viewer`: Read-only access to Dashboard, Queue, PDF/JSON Viewer, DAG, Reasoning, History, and Export downloads.
  - `reviewer`: All `viewer` permissions + document upload, bulk actions, JSON editing, field confirmation, manual linking, realignment, and HITL resume (`approve` / `edit_and_approve` / `reject` / `rerun`).
  - `admin`: All `reviewer` permissions + Vault Credentials management, global LLM/HITL policy edits, and User/Role management (`/api/v1/users`).
- **Real-Time SSE Isolation (`routers/events.py`):**
  - A single `EventBroadcaster` maintains PostgreSQL `LISTEN fidp_global_events` and `LISTEN fidp_run_events` connections.
  - SSE endpoints resolve user claims in a short-lived `SessionLocal()` block (never holding `get_db()` open across the long-lived stream) and filter every `PipelineEvent` against the subscriber's `(user_id, org_id)` before yielding `SseEnvelope` frames.

---

## 5. Observability & Two-Tier Tracing

1. **Tier 1 — Always-On In-DB Operational Ledger (`llm_calls` + `audit_events` + `run_nodes`):**
   - Zero external dependencies. Every HTTP request generates or propagates W3C `traceparent` / `X-Trace-ID` headers (`tracing.py`), passed into `ProcessDocumentJob.trace_id` and `LlmCallRecord`.
   - `node_extract` records `LlmCallRecord` on **both** successful extractions and provider/schema exceptions (committed before `@audit_node`'s rollback so error counts in `UsageSummary` and the Dashboard are always accurate).
2. **Tier 2 — Optional OpenTelemetry (OTLP):**
   - Enabled only when `FIDP_OTEL_ENDPOINT` is configured to a real collector endpoint (`init_opentelemetry` for FastAPI, `init_worker_opentelemetry` for the worker, and `start_span` using `fidp_contracts.llm.TRACING_ATTR_*` and `gen_ai.*` attributes).
   - When unset, `start_span` degrades to a zero-overhead `nullcontext()`, preserving air-gapped operation (`test_airgap.py`).
   - `FIDP_ENABLE_LANGSMITH` defaults to `False`, forcing `LANGCHAIN_TRACING_V2=false` unless explicitly enabled for local development debugging.

---

## 6. Export Profiles & Frontend Architecture

- **Multi-Profile Exports (`apps/api/src/fidp_api/pipeline/export.py`):**
  - `json` + `profile="clean"` (default): Emits only `{document_id, document_type, schema_version, version, document_info, extraction}` with `Decimal` values serialized as precision-safe strings.
  - `json` + `profile="audit"`: Emits the full `ExtractionResult` compliance envelope (`validation`, `corrections`, `approval`, `field_meta`, `node_ids`, plus `provenance` when `include_provenance=True`).
  - `csv` & `xlsx`: Multi-sheet exports driven by `DEFAULT_EXPORT_MAPPINGS` (or custom `ExportColumnMapping`).
- **Frontend (`apps/web`):**
  - **Dashboard (`/`):** 5-zone operational view hydrated from `GET /api/v1/dashboard` and auto-refreshed via SSE.
  - **Queue (`/queue`):** Paginated table, status filters, batch upload modal (with `realtime` vs `batch` mode selection), and bulk actions.
  - **Workspace (`/documents/:id`):** Split-pane `PdfViewport` + `MonacoJsonEditor` + `ReviewQueueSidebar` synchronized via `selectionStore` (with origin-guarded `shouldReveal()` to prevent scroll loops) and `draftStore` (pointer rekeying via `rekey.ts` on array mutations).