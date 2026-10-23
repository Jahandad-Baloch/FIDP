# Next steps: FIDP backend pipeline (M3), with M1 leftovers folded in

## What I see in the current state

- Contracts, aligner and geometry are done (63 tests passing, import-linter layering enforced). Contracts already include `PipelineState`, per-node outputs, `HitlInterrupt`/`HitlDecision`, `Job`, `RunConfigSnapshot` and `SseEnvelope`, so the graph has its typing ready.
- `apps/api/db/` the models in files (`models.py`, `queue.py`, `mapping.py`, `usage.py`) are referenced from contracts and core. The catalog generator doesn't detect SQLAlchemy 2.x `Mapped[]` declarations.
- Dependency gaps: `langgraph-checkpoint-postgres` (and probably `psycopg_pool`), `alembic` (NFR-DEP-3), a Postgres test fixture, and the type checker. The PRD says pyright, but mypy was recommended and is shows in the tree.
- There is no worker entrypoint, `Storage` implementation, LLM provider beyond `base.py`, or API routes yet. `docker-compose.yml` and CI are still open from M1, and a real Postgres is a prerequisite for everything below, so they come first.

## Decisions Made

| Question | Decision |
|---|---|
| Where does LangGraph live? | Only in `apps/api/.../pipeline/`. Node logic lives in `fidp_core` as plain functions over `Protocol` ports (`LlmClient`, `Storage`, `ResultRepo`), so core stays framework-free. Add an import-linter contract forbidding `langgraph` and `sqlalchemy` imports outside `fidp_api`. |
| Sync or async? | Sync SQLAlchemy 2 + psycopg3 for repositories, the worker and `PostgresSaver`. FastAPI routes are plain `def`. Only the SSE endpoint is async (psycopg async `LISTEN/NOTIFY`). LLM calls block anyway and sync keeps debugging simple. |
| What goes in graph state? | Ids and small outputs only (artifact ids, detected type, counts). The `LayoutIndex`, extraction and provenance live in artifacts and results tables. This keeps checkpoints small. |
| Worker process | `python -m fidp_api.worker`, same image as the API, so you still have three runtime containers. |
| Test database | Real Postgres (testcontainers locally, a service container in CI). `SKIP LOCKED`, JSONB and checkpointers can't be faked with SQLite. |
| Credentials in the worker | The worker decrypts the Fernet key per call from the DB. Keys never enter state, checkpoints, logs or events. |

## Plan

**Step 0: Close M1 (about 1 day)**
- `docker-compose.yml` (postgres, api, worker, web placeholder) with healthchecks.
- GitHub Actions: ruff, type checker, `lint-imports`, pytest with a Postgres service, schema export drift check.
- Fix the catalog generator so DB tables are listed.

**Step 1: Postgres foundation**
- Alembic with an initial migration. Tables: users, user_settings, provider_credentials, documents, runs, run_nodes, artifacts, results, corrections, jobs, usage, webhook endpoints and deliveries, audit.
- JSONB columns go through a small `PydanticJSON` type decorator. Repositories take and return contract models and never leak ORM objects.
- `user_id` on every table, and repository methods require it (NFR-SEC-3), with cross-user tests from the start.
- `Storage` protocol with a local-volume implementation (SHA-256 content addressing).
- Exit: round-trip tests for every table. Migration up and down in CI.

**Step 2: Postgres job queue**
- `claim_next()` using `FOR UPDATE SKIP LOCKED`, a lease and heartbeat column, and a reaper that returns jobs abandoned for more than 60 s to the queue (NFR-REL-3). Apply `RetryPolicy` with backoff. `NOTIFY` on enqueue.
- Exit: concurrency test with N workers and M jobs (no double claims), plus a crash test (kill mid-job and confirm the job is reclaimed).

**Step 3: LLM provider layer**
- Order: `FakeProvider` (deterministic, driven by synthetic ground truth), then OpenAI-compatible (covers Ollama/vLLM and OpenAI), then Anthropic. Google comes after the vertical slice.
- Every call returns `LlmCallRecord` with tokens, latency and cost computed from the model catalog. Bounded schema-validation retry (FR-EXT-5).

**Step 4: Graph and nodes**
- Nodes: `ingest → geometry → classify → extract → align → validate → hitl_gate → finalize`. Wrap each node in a decorator that writes `run_nodes` rows (status, attempt, metrics, `ErrorSpec`) and emits an event via NOTIFY, so node bodies stay pure.
- Classify: keyword heuristics first, then LLM fallback, and low confidence routes to the same `interrupt()` mechanism as the HITL gate (different `HitlInterrupt` kind).
- Checkpointer: `PostgresSaver` with `thread_id = run_id`. Use LangGraph retry policy for transient LLM errors, and resume from checkpoint for FR-PIPE-7.
- Graph is built per document type from the registry, with shared node implementations.
- `PipelineRunner` protocol: `start`, `resume(HitlDecision)`, `cancel`, `retry_from(node)`. Ship `LangGraphRunner` and a `SequentialFakeRunner` for tests (NFR-MNT-5).
- Exit: a synthetic statement goes through the full graph with the fake LLM to `needs_review`. Interrupt and resume works across a worker restart.

**Step 5: Thin API vertical slice**
- Routes: login (simple local auth), upload (dedup, limits), document list and detail, create run, SSE stream, get result, save with `version_conflict`, resume HITL, approve, JSON/CSV export.
- The worker handles `ProcessDocumentJob`. Re-runs create a new `RunConfigSnapshot` and result lineage.
- Exit (M3): `test_upload_to_needs_review` end to end against Postgres, plus the SSE event sequence asserted. Then one real-LLM smoke test on the public fixtures, gated behind an env var.

## Data model fixes to expect

- `PipelineState` and `Job` may need a `run_id`/`attempt` pairing with `RunConfigSnapshot`.
- Add a doc-type-aware `LayoutProfile` reference to the snapshot if it isn't there.
- If SSE needs replay after reconnect, add a monotonic event id to `SseEnvelope`.

Fix these as the tests hit them. Don't pre-audit.

## Risks

- **Checkpoint bloat or non-serializable state:** keep state to ids, and add a test asserting checkpoint size.
- **Interrupt and resume semantics:** write the resume test (Step 4 exit) before building the API on top.
- **Mixing sync/async DB access:** restrict async to the SSE listener.

## Task
Write the table schema and the node wrapper interface next, since those two decisions shape everything else.