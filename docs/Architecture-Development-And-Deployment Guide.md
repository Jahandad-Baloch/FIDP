# FIDP: Architecture, Local Development & Deployment Guide

## 1. How the System is Built (Architecture & Invariants)

FIDP is engineered around **deterministic spatial grounding, decoupled provenance, and strict contract typing**. Unlike naive document processing pipelines that ask an LLM to guess bounding box coordinates, FIDP separates **extraction** from **spatial alignment**.

```
                   ┌────────────────────────────────────────────────────────┐
                   │             Single Source of Truth                     │
                   │           (packages/contracts: Pydantic v2)            │
                   └───────────┬────────────────────────────────┬───────────┘
                               │                                │
                 Wire Schemas  │                                │ export_json_schema.py + json2ts
                               ▼                                ▼
┌──────────────────────────────────────────────┐  ┌──────────────────────────────────────────────┐
│             Backend Domain Core              │  │            Frontend React Workspace          │
│                                              │  │                                              │
│ • fidp_core: Monotone DP Aligner, Geometry   │  │ • contracts.d.ts: Exact TS Mirrors           │
│ • fidp_api: FastAPI, SKIP LOCKED Queue       │  │ • PdfViewport (pdfjs-dist Canvas + SVG)      │
│ • fidp_worker: LangGraph StateGraph DAG      │  │ • Monaco Editor (RFC 6901 JSON Pointers)     │
│ • fidp_eval: Benchmark Engine & Metrics      │  │ • SSE Event Bus & Pure Rekeying Engine       │
└──────────────────────────────────────────────┘  └──────────────────────────────────────────────┘
```

### The 5 Core Invariants

1. **Decoupled Provenance Maps (`ProvenanceMap`):**
   * The extraction payload (`BankStatementExtraction`, `InvoiceExtraction`) contains only clean domain data (numbers, dates, text).
   * Geometry coordinates live in a **sidecar map** (`provenance.links`), keyed by **RFC 6901 JSON pointers** (e.g. `/line_items/0/amount`). This ensures zero schema pollution and enables coordinate re-alignment without altering the business data.

2. **Deterministic Monotone DP Alignment:**
   * When aligning tabular items (transactions or line items), repeating values (e.g., identical charges of `$20.00`) cause naive nearest-neighbor matchers to fail.
   * FIDP uses **monotone sequence dynamic programming** ($O(N \times M)$) to guarantee that sequence ordering in the PDF is preserved without cross-over hallucinations.

3. **Sub-10ms Local Re-alignment (`apps/web/src/lib/`):**
   * The TypeScript client mirrors `fidp_core`'s alignment and review rules (`apps/web/src/lib/review.ts` and `apps/web/src/lib/rekey.ts`).
   * When an operator edits a number or adds an item in Monaco, the UI recomputes highlights and shifts JSON pointers **locally in $< 10\text{ms}$** without a server roundtrip.

4. **PostgreSQL `SKIP LOCKED` Work Queue (`apps/api/src/fidp_api/db/queue.py`):**
   * No Redis, RabbitMQ, or Celery. Background jobs are managed directly in PostgreSQL using `SELECT ... FOR UPDATE SKIP LOCKED`.
   * Workers maintain a heartbeat lease; if a worker crashes, the background reaper marks stale jobs for reclamation.

5. **Strict Contract Drift Prevention:**
   * Python Pydantic models in `packages/contracts` are the single source of truth.
   * `scripts/export_json_schema.py` emits `contracts.schema.json`.
   * `json-schema-to-typescript` compiles that schema into `apps/web/src/lib/contracts.d.ts`. CI fails if the schemas diverge.

---

## 2. Monorepo Structure & Package Boundaries

The repository is organized into four Python packages (managed via `uv`) and one TypeScript frontend (managed via `npm`):

| Path | Package | Responsibility | Dependencies |
| :--- | :--- | :--- | :--- |
| `packages/contracts/` | `fidp-contracts` | Wire contracts, enums, DB models, JSON schemas | Pure Pydantic v2 (zero framework code) |
| `packages/core/` | `fidp-core` | PDF geometry extraction, layout adapter, DP aligner, validation | `pdfplumber`, `rapidfuzz`, `fidp-contracts` |
| `apps/api/` | `fidp-api` | FastAPI REST API, background worker, LangGraph runner, exports | `fastapi`, `sqlalchemy`, `psycopg`, `langgraph` |
| `apps/web/` | `fidp-web` | Operator triage dashboard, Monaco JSON workspace, PDF viewer | React 18, Monaco, Vite, `@xyflow/react` |
| `eval/` | `fidp-eval` | Synthetic PDF generators, benchmarking harness, scorecard generator | `reportlab`, `fidp-core`, `fidp-contracts` |

---

## 3. The `uv` Workspace Environment (Python)

[`uv`](https://github.com/astral-sh/uv) manages the Python root workspace with high performance.

### Essential `uv` Commands

```bash
# 1. Sync all workspace packages and lock dependencies
uv sync --all-packages

# 2. Run any command or script inside the shared virtualenv
uv run python -c "import fidp_contracts, fidp_core, fidp_api, fidp_eval; print('Workspace OK')"

# 3. Run formatters and linters
uv run ruff check --fix . && uv run ruff format .

# 4. Run static type checking across the entire monorepo
uv run mypy . --exclude-gitignore

# 5. Run the entire pytest test suite (contracts, core, api, eval)
uv run pytest
```

### Updating Contracts & TypeScript Bindings

Whenever you modify any model in `packages/contracts`:
```bash
# Export the Pydantic models to JSON schema
uv run python scripts/export_json_schema.py build/contracts.schema.json

# Compile the JSON schema into TypeScript interfaces
npx json-schema-to-typescript -i build/contracts.schema.json \
  -o apps/web/src/lib/contracts.d.ts --unreachableDefinitions
```

---

## 4. How to Run Locally

### Approach A: Full Production Stack via Docker Compose (Recommended)

To run the complete 4-container production topology:

```bash
# 1. Boot PostgreSQL 17, API, Worker, and Nginx Web
docker compose up -d

# 2. Check container health status
docker compose ps

# 3. Seed the database with realistic demo data
docker compose exec api python -m fidp_api.db.seed
```

Access the services:
* **Web Workspace:** [http://localhost](http://localhost) (Port 80)
* **Backend OpenAPI Docs:** [http://localhost:8000/docs](http://localhost:8000/docs)
* **Healthcheck:** [http://localhost:8000/api/health](http://localhost:8000/api/health)

---

### Approach B: Local Development (Hot Reloading for Web & API)

For daily development with fast iteration:

#### Step 1: Start PostgreSQL
```bash
docker compose up -d postgres
```

#### Step 2: Run the FastAPI Backend
```bash
# Terminal 1
uv run uvicorn fidp_api.main:app --host 0.0.0.0 --port 8000 --reload
```

#### Step 3: Run the Background Queue Worker
```bash
# Terminal 2
uv run python -m fidp_api.worker
```

#### Step 4: Seed Initial Data
```bash
uv run python -m fidp_api.db.seed
```

#### Step 5: Start the Frontend Vite Dev Server
```bash
# Terminal 3
cd apps/web
npm install
npm run dev
```
The frontend starts at [http://localhost:5173](http://localhost:5173). Calls to `/api` are automatically proxied to `http://localhost:8000` via `vite.config.ts`.

---

## 5. Working in the Frontend (`apps/web`)

### Architecture of the Review Workspace

The review interface (`/documents/:id`) synchronizes three main components through a central Zustand selection bus (`apps/web/src/lib/stores/selectionStore.ts`):

```
       ┌─────────────────────────────────────────────────────────────┐
       │                Selection Bus (Zustand Store)                │
       │  pointer: "/line_items/0/amount" · origin: "pdf" | "json"   │
       └──────────────┬──────────────────────────────┬───────────────┘
                      │                              │
         Target Line  │                              │ Bounding Rect
                      ▼                              ▼
       ┌─────────────────────────────┐┌──────────────────────────────┐
       │     MonacoJsonEditor        ││         PdfViewport          │
       │ • Gutter warning badges     ││ • High-DPI canvas render     │
       │ • Validation wavy underlines││ • SVG Highlight Layer        │
       │ • Smooth line scroll        ││ • Word click-target hitboxes │
       └─────────────────────────────┘└──────────────────────────────┘
```

### Selection Bus Dispatch Flow
1. An operator clicks a word or bounding box on the PDF canvas.
2. `InteractionLayer.tsx` looks up the word in `wordIndex` and dispatches:
   ```ts
   dispatch({ type: 'clickWords', wordIds: [word.id], candidates: [...] })
   ```
3. `selectionStore` updates `pointer` to `"/line_items/0/amount"`.
4. `MonacoJsonEditor` detects that the selection origin is `'pdf'` (not `'json'`), locates the line number via `JsonPointerMap`, smooth-scrolls to the target line, and renders the active line decoration `.selected-json-line`.

### Keyboard Shortcuts

| Shortcut | Action | Scope |
| :--- | :--- | :--- |
| `J` / `K` | Select Next / Previous review queue item | Review Workspace |
| `C` | Confirm selected field (clears review badge) | Review Workspace |
| `E` | Shift focus directly to the Monaco editor line | Review Workspace |
| `1` – `4` | Resolve ambiguous match to Candidate 1..4 | Ambiguity Card |

---

## 6. How the Pipeline Processes a Document

When a document is uploaded, it transitions through a LangGraph StateGraph DAG:

```
[Ingest] ──► [Geometry] ──► [Classify] ──► [Extract] ──► [Align] ──► [Validate] ──► [HITL Gate]
                                                                                          │
                                             ┌────────────────────────────────────────────┴──────────┐
                                             ▼                                                       ▼
                                     (Clean & Auto-Approve)                                (Discrepancies / Checks Failed)
                                      DocumentStatus.APPROVED                                DocumentStatus.NEEDS_REVIEW
                                             │                                                       │
                                             ▼                                                       ▼
                                         [Export]                                            Operator Reviews in UI
```

1. **Ingest (`node_ingest`):** Validates the PDF stream and registers the source artifact.
2. **Geometry (`node_geometry`):** Runs `pdfplumber` to extract words, lines, and layout bands. Clusters table columns and key-value blocks into a wire `LayoutIndex`.
3. **Classify (`node_classify`):** Detects whether the file is a `bank_statement` or `invoice` based on lexical markers and table structures.
4. **Extract (`node_extract`):** Sends layout lines to the LLM (OpenAI, Claude, or local Ollama/vLLM) and performs schema-retry repairs if JSON violates Pydantic constraints.
5. **Align (`node_align`):** The Monotone DP aligner maps extracted table rows and scalar fields to exact coordinates, producing the `ProvenanceMap`.
6. **Validate (`node_validate`):** Pure arithmetic checks (e.g., verifying running balance chains, summing invoice line items, checking due dates) produce a `ValidationReport`.
7. **HITL Gate (`node_hitl_gate`):** If any check fails, confidence falls below threshold, or review items remain, the graph interrupts and sets status to `needs_review`. Otherwise, it marks the document `approved`.

---

## 7. Production Deployment & Security

### Multi-Container Topology (`docker-compose.yml`)

In production environments, the system runs as four isolated containers:
1. **`fidp_postgres` (`postgres:17-alpine`):** Stores documents, versions, encrypted credentials, and acts as the `SKIP LOCKED` task broker.
2. **`fidp_api`:** Stateless FastAPI service providing REST endpoints, layout slicing, and file downloads.
3. **`fidp_worker`:** Background daemon claiming queue jobs and running pipeline DAGs.
4. **`fidp_web`:** Alpine Nginx container serving compiled static assets and reverse-proxying API/SSE calls with optimized buffering settings.

### Air-Gapped & Sovereign Execution (Zero External Data Leakage)

To run in air-gapped environments without outbound calls to external LLM providers:
1. Deploy a local inference server on the private network (e.g., [vLLM](https://github.com/vllm-project/vllm) or [Ollama](https://ollama.ai/)).
2. Configure settings in `/settings`:
   * **Provider:** `openai_compatible`
   * **Model:** `llama3.2` or `mistral-large`
   * **Base URL:** `http://ollama-host:11434/v1`
3. Network isolation tests (`apps/api/tests/test_airgap.py`) verify that all socket calls to external providers (`api.openai.com`, `api.anthropic.com`, `openrouter.ai`) are blocked.

### Key Environment Variables

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `FIDP_DATABASE_URL` | `postgresql+psycopg://fidp:fidp@localhost:5432/fidp` | Database connection string |
| `FIDP_STORAGE_DIR` | `/data/artifacts` | Content-addressed artifact root |
| `FIDP_MASTER_KEY` | None | Base64 32-byte Fernet key for credential encryption |
| `OPENROUTER_URL` | `https://openrouter.ai/api/v1` | Custom gateway endpoint for OpenRouter models |

---

## 8. Verifying the Entire System (Automated Master Gate)

To execute the automated end-to-end verification gate across all five packages:

```bash
# Run the complete test, security, benchmark, and typecheck suite
./scripts/verify_m7.sh
```

This single command executes:
1. Ruff format and MyPy strict typechecks across 124+ files.
2. Secret, PII, and AGPL license compliance audits.
3. Contract schema drift verification between Python and TypeScript.
4. All 95 backend unit and integration tests.
5. Headless evaluation benchmarks (`fidp_eval`) producing Markdown scorecards.
6. Playwright end-to-end browser tests in headless Chromium.