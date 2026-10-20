# FIDP: development environment and workspace summary

## Environment

| Item | Choice |
|---|---|
| OS / location | WSL2 Ubuntu; repo under `~/projects/...` on ext4, never `/mnt/c` |
| Python | 3.12 (`.python-version`), managed with **uv** |
| Node | 22 LTS, installed inside WSL (for example via fnm) |
| Database | PostgreSQL 16 in Docker Compose (Docker Desktop with WSL integration) |
| Editor | VS Code with Remote-WSL, Ruff extension, interpreter `.venv/bin/python` |
| Task runner | `just`: `sync`, `lint`, `test`, `gen-contracts`, `check-drift`, `dev-api`, `dev-web`, `db-up` |
| Config | `FIDP_*` env vars, `.env.example` committed, `.env` gitignored |
| Git | `.gitattributes` with `* text=auto eol=lf`; ignore `__pycache__`, `.venv`, `node_modules`, `fixtures/private/` |

## uv workspace

A **virtual root** (`package = false`) holds the shared dev tools and lists the members:

```
fidp/
├─ packages/contracts   → fidp-contracts
├─ packages/core        → fidp-core
├─ apps/api             → fidp-api
├─ eval                 → fidp-eval
└─ apps/web             (Node app, outside uv)
```

Every Python member uses a `src/<name>/` layout, hatchling with an explicit `packages = [...]` wheel target, and `{ workspace = true }` sources.

**Layering (enforced with import-linter):** `fidp_api | fidp_eval` → `fidp_core` → `fidp_contracts`. Contracts import no heavy libraries (no fastapi, sqlalchemy, pdfplumber, rapidfuzz or langgraph).

## Packages in one line each

| Package | Purpose |
|---|---|
| `fidp-contracts` | Pure Pydantic wire contracts. The single source of truth for the API, the stored JSONB and the generated TypeScript types. |
| `fidp-core` | Framework-free domain logic: geometry index, aligner, document-type plugins, review queue, webhook signing, result migrations. |
| `fidp-api` | FastAPI service, Postgres persistence and job queue, LangGraph pipeline, LLM provider adapters, SSE, auth. |
| `fidp-eval` | Evaluation harness: synthetic statement generator, ground truth, scoring, benchmark runner and report. |
| `apps/web` | React dashboard (PDF↔JSON sync, queue, settings, pipeline graph) plus its pure, tested logic layer. |

## Data models by package

**`fidp-contracts`** (about 136 wire models, flat modules; `doctypes/` holds the extraction schemas):
- **Foundation:** `Contract` base, `JsonPointer`, `Rect`, `NodeId`, `ApiError`, `Paged`, `ErrorCode`/`ErrorSpec`
- **Document types:** `DocumentType`, `DocumentTypeDescriptor`, `BankStatementExtraction`, `InvoiceExtraction`, `BankStatementResult`/`InvoiceResult`
- **Results:** `ExtractionResult[T]`, `DocumentInfo`, `FieldMeta`, `Correction`, `ValidationReport`/`ValidationCheck`, `Approval`
- **Layout and provenance:** `LayoutIndex` (+ page, word, line, segment, table, row, cell, key-value), `ProvenanceMap`, `Link`, `Span`, `LinkStatus`
- **Alignment:** `LayoutProfile`, `ArrayBinding`, `ScalarBinding`, `AlignerConfig`, `AlignmentReport`, `RealignRequest/Response`, `ManualLinkRequest`
- **Pipeline and queue:** `PipelineDefinition`, `PipelineRun`, `PipelineNodeState`, `PipelineState` + node outputs, `HitlInterrupt`/`HitlDecision`, `Job` + payloads, `RetryPolicy`, SSE events and `SseEnvelope`
- **Users and settings:** `UserProfile`, `UserSettings`, `LlmSelection`, `HitlPolicy`, `Role`, credential views, `ModelCatalogEntry`
- **Queue and views:** `DocumentRecord`, `ReviewSummary`, `BootstrapResponse`, list, bulk and detail models, `LayoutPageSlice`, auth models, `SaveResultRequest`
- **LLM and usage:** `LlmRequest/Response`, `LlmExtractionEnvelope`, `TokenUsage`, `LlmCallRecord`, `PromptVersion`, `UsageSummary`
- **Export and webhooks:** `ExportRequest/Record`, `ExportColumnMapping`, `WebhookEndpoint`, `WebhookDelivery`, `WebhookPayload`
- **Evaluation and audit:** `SyntheticDocSpec`, `GroundTruth`, `EvalDataset`, `EvalMetrics`, `EvalRun`, `AuditEvent`
- **Also here:** a small `testing.py` of factories

**`fidp-core`** (internal, non-wire):
- Geometry index structures (`Word`, `Line`, `Segment`, `Row`, `Cell`)
- Aligner internals (`LayoutView`, `Cand`, `ItemResult`, `FieldResult`, `AlignmentOutput`)
- Document-type profiles and default export mappings
- The default pipeline catalog
- `compute_review_items`
- Result-migration registry

**`fidp-api`:**
- 16 SQLAlchemy tables: users, settings, credentials, documents, runs, run nodes, artifacts, results, corrections, jobs, LLM calls, audit events, exports, webhook endpoints, webhook deliveries and eval runs
- Contract↔row mappers
- App settings (`pydantic-settings`)
- Queue API, `CredentialVault`, provider-adapter interface

**`fidp-eval`:**
- Synthetic-document generator
- Scorer (IoU, precision, recall)
- Markdown report renderer
- Benchmark runner/CLI

**`apps/web`:**
- **Generated:** `contracts.d.ts` from the contracts' JSON Schema
- **Client-only:** `SelectionState`, `EditorDraft`/`UndoEntry`, `ViewerState`, `ManualLinkDraft`, `PanelLayout`, `QueueView`, `UploadItem`, `SseConnectionState`, `ToastMessage`, `HighlightRect`, `PointerRangeIndex`, `WordIndex`, React Flow data types, `ExportDialogState`
- **Zod schemas:** settings, credentials, webhooks, export, upload

## Python libraries per package

| Package | Runtime dependencies |
|---|---|
| contracts | `pydantic` |
| core | `fidp-contracts`, `pdfplumber`, `rapidfuzz` |
| api | `fidp-contracts`, `fidp-core`, `fastapi`, `uvicorn[standard]`, `sqlalchemy`, `psycopg[binary]`, `alembic`, `pydantic-settings`, `python-multipart`, `httpx`, `PyJWT`, `argon2-cffi`, `cryptography`, `langgraph`, `langgraph-checkpoint-postgres`, `opentelemetry-api/sdk/instrumentation-fastapi`; extras: `openai`, `anthropic` |
| eval | `fidp-contracts`, `fidp-core`, `reportlab` |
| root dev group | `pytest`, `pytest-asyncio`, `ruff`, `mypy` (+ pydantic plugin), `import-linter`, `pre-commit` |

**Web (npm):**
- **Runtime:** `react`, `react-dom`, `zustand`, `@tanstack/react-query`, `zod`, `jsonc-parser`, `pdfjs-dist`, `monaco-editor`, `@xyflow/react`, Tailwind, shadcn/ui
- **Dev:** `typescript`, `vite`, `vitest`, `@playwright/test`, `msw`, `json-schema-to-typescript`

## Other important aspects

- **Contracts drive everything.** Pydantic → JSON Schema → TypeScript. Drift checks as tests: the schema bundle, the model catalog, the review-queue parity fixture and the pipeline fixture.
- **CI (GitHub Actions):**
  - `ruff`, `mypy`, `lint-imports`, `uv lock --check`
  - `pytest` against a **Postgres service container**
  - `vitest` and `tsc --noEmit`
  - Playwright e2e
  - A schema-regeneration-diff step
- **Testing status so far:** the DB and queue were verified on SQLite only. Postgres concurrency (`SKIP LOCKED`) needs a CI test. No type checker has been run on the code yet.
- **Security:** provider keys and webhook secrets are Fernet-encrypted at rest and shown only once. Webhooks need SSRF protection (blocking private addresses) before public exposure. Passwords hashed with Argon2, auth via JWT with a local single-user mode.
- **Privacy:** real statements live only under `fixtures/private/` (gitignored). Committed fixtures are synthetic with fake data. Your pasted statement contained real personal details, so keep it out of git.
- **Observability:** OpenTelemetry spans on LLM calls (token, latency and cost attributes), with `trace_id` stored on runs and nodes.
- **Extensibility:** a new document type means one schema in `contracts/doctypes/` plus one directory in `core/doctypes/` (profile, export mapping, validators, prompt).
- **Licensing:** Apache-2.0 for the public repo; avoid AGPL dependencies such as PyMuPDF.

