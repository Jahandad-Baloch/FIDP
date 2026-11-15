# Document: Context & Navigation Guide

**Audience:** Code generation tools, and human engineers.  
**Purpose:** Provide strict architectural boundaries, directory mappings, naming conventions, and targeted task-to-module navigation rules to prevent context saturation and eliminate accidental modifications of out-of-scope files.

---

### 1. Architectural Guardrails & Invariants

```
               STRICT ARCHITECTURAL LAYERING
  
       ┌──────────────────────────────────────────┐
       │   apps/api   │   apps/web   │    eval    │
       └────────────────────┬─────────────────────┘
                            │ (Imports Allowed)
                            ▼
       ┌──────────────────────────────────────────┐
       │             packages/core                │  <-- Framework-Free Domain Logic
       └────────────────────┬─────────────────────┘
                            │ (Imports Allowed)
                            ▼
       ┌──────────────────────────────────────────┐
       │           packages/contracts             │  <-- Single Source of Truth
       └──────────────────────────────────────────┘
```

#### Rule 1: Layering Purity (Enforced by `import-linter`)
* **`packages/contracts`** imports **only** Pydantic, Python stdlib, and typing utilities. It must **never** import from `fidp_core`, `fidp_api`, or any third-party frameworks.
* **`packages/core`** contains pure domain algorithms (geometry, alignment, validation, review queue math). It must **never** import FastAPI, SQLAlchemy, LangGraph, or any HTTP/database clients.
* **`apps/api`** contains orchestration, persistence, database models, and web servers. It imports from `fidp_contracts` and `fidp_core`.

#### Rule 2: Single Source of Truth for Data Models
* All wire models, shared enums, and API envelopes are Pydantic v2 models inheriting from `fidp_contracts.common.Contract`.
* Configuration: `model_config = ConfigDict(extra="forbid", populate_by_name=True)`.
* Every change to a contract in Python requires running:
  ```bash
  uv run python scripts/export_json_schema.py build/contracts.schema.json
  cd apps/web && npm run gen:contracts
  ```
* Do **not** hand-edit `apps/web/src/lib/contracts.d.ts`.

#### Rule 3: Lightweight Pipeline Graph State
* In `apps/api/src/fidp_api/pipeline/`, the LangGraph `PipelineState` stores **only** identifiers and scalars (`document_id`, `run_id`, `source_artifact_id`, `layout_artifact_id`, `result_id`).
* Large payloads (`LayoutIndex`, extraction JSON, `ProvenanceMap`) are stored in database tables or artifact files. Never place raw PDF bytes or layout trees into graph checkpoints.

#### Rule 4: Multi-Tenant Query Scoping
* Every database query in `apps/api` must filter on `user_id` (**NFR-SEC-3**).
* Never expose raw database IDs or autoincrement primary keys across the API. Use UUIDv4 hex prefixes (e.g., `doc_xxxxxxxxxxxx`, `n_xxxxxxxxxx`).

#### Rule 5: Financial Precision
* Currency amounts are **always** `Decimal`, never `float` (**NFR-ACC-2**).
* In Pydantic wire models, Decimals serialize to strings in JSON mode (`mode="json"`).

---

### 2. Workspace Map & Module Responsibilities

```text
fidp/
├── packages/
│   ├── contracts/             # Wire contracts, API schemas, shared types
│   │   └── src/fidp_contracts/
│   │       ├── alignment.py   # Aligner configs, bindings, candidate spans
│   │       ├── artifacts.py   # Artifact models (PDF, Layout, Exports)
│   │       ├── audit.py       # Security & user audit event schemas
│   │       ├── catalog.py     # Static model catalog & pipeline graphs
│   │       ├── common.py      # Primitives (Rect, JsonPointer, NodeId, ApiError)
│   │       ├── doctypes/      # Document plugin schemas (bank_statement, invoice)
│   │       ├── documents.py   # DocumentRecord, DocumentStatus state machine
│   │       ├── errors.py      # ErrorCode enum, ApiError factory, specs
│   │       ├── layout.py      # LayoutIndex, LayoutWord, LayoutLine, Table
│   │       ├── llm.py         # LlmRequest, LlmResponse, TokenUsage, calls
│   │       ├── pipeline/      # PipelineState, RunConfigSnapshot, SSE events
│   │       ├── provenance.py  # Link, Span, Candidate, ProvenanceMap
│   │       ├── results.py     # ExtractionResult[T], FieldMeta, Correction
│   │       ├── settings.py    # UserSettings, HitlPolicy, LlmSelection
│   │       └── views.py       # Frontend view models (Bootstrap, Detail, Slices)
│   │
│   └── core/                  # Pure domain logic (No DB, No LangGraph, No API)
│       └── src/fidp_core/
│           ├── aligner/       # Sequence matching (DP), scalar & row alignment
│           ├── doctypes/      # Document plugins (descriptors, profiles, exports)
│           ├── geometry/      # pdfplumber geometry indexer & layout adapter
│           ├── validation/    # Deterministic checks (bank statements, invoices)
│           ├── pointers.py    # RFC 6901 pointer resolution & iteration
│           ├── review.py      # Review queue logic (matches TypeScript mirror)
│           └── cost.py        # Token usage cost calculation
│
├── apps/
│   ├── api/                   # Backend API, persistence, queue, orchestration
│   │   └── src/fidp_api/
│   │       ├── db/            # SQLAlchemy 2.0 models, mappers, queue, usage
│   │       ├── pipeline/      # LangGraph runner, node implementations
│   │       ├── providers/     # LLM adapters (OpenAI, Anthropic, Fake)
│   │       ├── routers/       # FastAPI route controllers
│   │       ├── main.py        # FastAPI entrypoint, CORS, health probes
│   │       ├── security.py    # Fernet credential vault & key generator
│   │       ├── settings.py    # AppSettings (BaseSettings environment config)
│   │       ├── storage.py     # Content-addressed local filesystem storage
│   │       └── worker.py      # Queue worker polling loop
│   │
│   └── web/                   # Frontend SPA (React, TypeScript, Vite, Nginx)
│       └── src/
│           ├── lib/           # Stores, sync buses, Zod schemas, mirrors
│           │   ├── contracts.d.ts # AUTO-GENERATED - DO NOT EDIT MANUALLY
│           │   ├── flowGraph.ts   # React Flow DAG generator with cycle detection
│           │   ├── provenance.ts  # Word indexer & highlight bounding builder
│           │   ├── rekey.ts       # Array mutation pointer remapping
│           │   ├── review.ts      # TypeScript mirror of core/review.py
│           │   ├── schemas.ts     # Zod form validation schemas
│           │   ├── selection.ts   # Cross-pane selection synchronization store
│           │   └── types.ts       # Client-only UI types & view models
│           ├── components/    # PDF viewer, Monaco editor, review queue UI
│           └── App.tsx        # Application root
│
├── scripts/
│   └── export_json_schema.py  # Generates build/contracts.schema.json
├── fixtures/                  # Labeled synthetic test PDFs and ground truth
└── docker-compose.yml         # 4-container production deployment
```

---

### 3. Task-to-Module Navigation Matrix

When given a development task, **read and modify only the targeted files listed below**. Do not inspect or load the entire codebase into your context.

| Task Category | Primary Files to Read / Edit | Verification Command |
| :--- | :--- | :--- |
| **Modify API Contract or Wire Model** | 1. `packages/contracts/src/fidp_contracts/{target}.py`<br>2. `scripts/export_json_schema.py` (if generic instance added) | `uv run python scripts/export_json_schema.py build/contracts.schema.json`<br>`cd apps/web && npm run gen:contracts` |
| **Modify Table Alignment / Provenance** | 1. `packages/core/src/fidp_core/aligner/rows.py`<br>2. `packages/core/src/fidp_core/aligner/engine.py`<br>3. `packages/core/src/fidp_core/aligner/view.py` | `uv run pytest eval/tests/test_aligner_e2e.py` |
| **Modify Geometry Indexing / Columns** | 1. `packages/core/src/fidp_core/geometry/geometry_index.py`<br>2. `packages/core/src/fidp_core/geometry/layout_adapter.py` | `uv run pytest eval/tests/test_geometry_index.py` |
| **Add or Edit Validation Rule** | 1. `packages/core/src/fidp_core/validation/{doctype}.py`<br>2. `packages/core/src/fidp_core/doctypes/{doctype}.py` (register descriptor) | `uv run pytest packages/core/tests/test_validation_{doctype}.py` |
| **Database Schema / Migration** | 1. `apps/api/src/fidp_api/db/models.py`<br>2. `apps/api/src/fidp_api/db/mapping.py`<br>3. `apps/api/migrations/` | `cd apps/api && uv run alembic upgrade head` |
| **Postgres Queue & Worker Logic** | 1. `apps/api/src/fidp_api/db/queue.py`<br>2. `apps/api/src/fidp_api/worker.py` | `uv run pytest apps/api/tests/test_queue.py` |
| **LLM Provider Adapter** | 1. `apps/api/src/fidp_api/providers/base.py`<br>2. `apps/api/src/fidp_api/providers/{provider}.py` | `uv run pytest apps/api/tests/test_providers.py` |
| **LangGraph Pipeline Node** | 1. `apps/api/src/fidp_api/pipeline/runner.py`<br>2. `apps/api/src/fidp_api/pipeline/nodes.py` | `uv run pytest apps/api/tests/test_pipeline.py` |
| **FastAPI HTTP Endpoint** | 1. `apps/api/src/fidp_api/routers/{domain}.py`<br>2. `apps/api/src/fidp_api/main.py` | `uv run pytest apps/api/tests/test_backend.py` |
| **Frontend Selection / Highlights** | 1. `apps/web/src/lib/selection.ts`<br>2. `apps/web/src/lib/provenance.ts`<br>3. `apps/web/src/lib/types.ts` | `cd apps/web && npx tsc --noEmit` |
| **Frontend Form / Settings Schema** | 1. `apps/web/src/lib/schemas.ts` | `cd apps/web && npm test schemas.test.ts` |
| **Review Queue Computation** | 1. `packages/core/src/fidp_core/review.py` (Python)<br>2. `apps/web/src/lib/review.ts` (TypeScript Mirror) | `uv run pytest packages/core/tests/test_review.py`<br>`cd apps/web && npm test review.parity.test.ts` |

---

### 4. Code Conventions and Pitfalls for Agents

#### 1. TypeScript Strict Null Checks & Pydantic Defaults
Pydantic fields with default values (`links: dict = {}`, `nodes: list = []`) generate optional properties (`links?: { [k: string]: Link }`) in `contracts.d.ts`.
* **Incorrect:** `Object.entries(result.provenance.links)` (throws `TS18048`).
* **Correct:** `Object.entries(result.provenance?.links ?? {})`.
* **Incorrect:** `(a, b) => b.attempt - a.attempt` (throws `TS18048`).
* **Correct:** `(a, b) => (b.attempt ?? 1) - (a.attempt ?? 1)`.

#### 2. Candidate Spans vs. Candidate Groups
* `Link.candidates` is of type `Candidate[]`, **not** a flat `Span[]`.
* A `Candidate` has the structure `{ spans: Span[]; score?: number | null }`.
* When indexing words:
  ```typescript
  const candidateSpans = (link.candidates ?? []).flatMap((c: Candidate) => c.spans ?? []);
  const allSpans = [...(link.spans ?? []), ...candidateSpans];
  ```

#### 3. Execution Context in Containers
* The backend runs on **Python 3.13** inside Docker (`fidp_api` and `fidp_worker`).
* When writing Docker commands, execute binaries directly (e.g., `["uvicorn", "fidp_api.main:app", ...]`), as `.venv/bin` is already in `$PATH`. Do not invoke `uv run` inside production container runtimes.

#### 4. Import Layering Enforcement
Before committing any changes to core or API code, always execute:
```bash
uv run ruff check .
uv run mypy packages/contracts packages/core apps/api
uv run lint-imports
```
If `lint-imports` fails with a contract breach (e.g., core importing from API), the pull request will be blocked by CI.