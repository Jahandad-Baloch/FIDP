# FIDP — Financial Intelligent Document Processing Platform

<div align="center">

[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.13-3776AB.svg?logo=python)](https://python.org)
[![TypeScript](https://img.shields.io/badge/TypeScript-7.0-3178C6.svg?logo=typescript)](https://www.typescriptlang.org/)
[![Docker](https://img.shields.io/badge/Docker-Production%20Stack-2496ED.svg?logo=docker)](docker-compose.yml)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-17-4169E1.svg?logo=postgresql)](https://www.postgresql.org/)
[![CI](https://github.com/Jahandad-Baloch/FIDP/actions/workflows/ci.yml/badge.svg)](https://github.com/Jahandad-Baloch/FIDP/actions/workflows/ci.yml)

**Verifiable PDF-to-JSON extraction for financial documents: every extracted field links back to the exact word and bounding box it came from.**

[![Watch the 2-minute demo](docs/snaps/video-thumb.png)](https://youtu.be/LgWTyBZuL-g)

![Click a JSON field, jump to its PDF location, and back](docs/snaps/provenance-sync.gif)

</div>

FIDP is a self-hosted, contract-first, human-in-the-loop platform for extracting, validating, aligning, and auditing structured data from digital bank statements and invoices. **FIDP Studio** is its React review workspace.

## Control-Plane & Inference Systems Architecture

FIDP implements a self-hosted **AI inference & document control plane** designed for strict correctness, multi-tenant isolation, and sovereign deployments:

- **AuthN/AuthZ & Secrets Vault:** `scrypt` password hashing, HS256 JWT + `HttpOnly` sessions, `admin`/`reviewer`/`viewer` RBAC, `org_id`/`user_id` tenant isolation across DB and SSE streams, Fernet-encrypted API key vault (`FIDP_MASTER_KEY`), and configurable PII masking.
- **Inference Gateway & Metering:** Provider-agnostic routing (**Cohere `/v2/chat`**, OpenAI, Anthropic, Google Gemini, OpenRouter, local **vLLM/Ollama**), 50%-discounted async **Batch API** pipeline (`pre_extract` / `post_extract` graph split), bounded schema self-repair retries, and per-call token/latency/error/cost metering (`llm_calls`).
- **Concurrency, Rate Limiting & Backpressure:** PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED` work queue with monotonic `fence_token` split-brain protection, lease heartbeats, `Idempotency-Key` intake replay safety, per-tenant sliding-window rate limiting (`429` + `Retry-After`), queue-depth backpressure (`503`), and optimistic concurrency (`409` vs `422`).
- **Sovereign & Air-Gap Observability:** `FIDP_SOVEREIGN_MODE` endpoint host allowlisting, W3C `traceparent` propagation linking FastAPI → Postgres (`Psycopg`) → Worker → `httpx` LLM spans in **OpenTelemetry / Jaeger** (zero outbound calls when disabled), and 5 CI gates (Ruff, Mypy, `import-linter`, Pydantic→TS schema parity, zero-AGPL license audit).

## Why it's built this way

- **LLMs extract, code verifies.** Arithmetic balance chains, totals reconciliation, and chronology checks run deterministically, so a model that swaps a deposit for a withdrawal is caught instead of reaching the ledger.
- **Provenance is computed, not trusted.** PDF-to-JSON alignment is a deterministic monotone DP over `pdfplumber` geometry, kept in a sidecar `ProvenanceMap` rather than asking the model for coordinates.
- **One contract, three layers.** Pydantic v2 models generate the JSON Schema and TypeScript types, and CI fails on drift.
- **Boring infrastructure on purpose.** PostgreSQL `SKIP LOCKED` job queue, `LISTEN/NOTIFY` for live SSE, and no separate broker. Zero AGPL dependencies.
- **Air-gap safe observability.** An in-DB LLM call ledger always runs; OpenTelemetry/Jaeger export is a strict no-op unless configured.
- **Provider-agnostic.** Cohere, OpenAI, Anthropic, Gemini, or local vLLM, swapped with no code changes, plus ~50% cheaper batch mode.

## Benchmarks & Guardrail Evaluation (`eval/`)

FIDP evaluates its geometry, alignment, and deterministic verification pipeline across three tiers using a renderer-captured `DrawLedger` ground-truth harness (`eval/src/fidp_eval/truth.py`) — never circular `GeometryIndex` self-truth:

### Tier 1 — Deterministic Alignment & Latency (`gold` Splits)

| Dataset | Docs | Scored Links | Link Precision | Link Recall | Coverage | Mean IoU | Row Match | Aligner Time | Total (Geom + Align) | Report |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `ds_bank_statement_gold` | 1 | 98 | **100.0%** | **100.0%** | **100.0%** | **1.00** | **100.0%** | 22.0 ms | 112.5–128.2 ms | [scorecard](eval/reports/bank_statement_scorecard.md) |
| `ds_invoice_gold` | 3 | 69 | **100.0%** | **100.0%** | **100.0%** | **1.00** | **100.0%** | 4.5–5.8 ms | 22.9–39.2 ms | [scorecard](eval/reports/invoice_scorecard.md) |

*Every PR in CI enforces `STATEMENT_GATES` (`P/R/Coverage/Row ≥ 95%`, `IoU ≥ 0.85`), `INVOICE_GATES` (`P/Row ≥ 90%`, `R/Coverage ≥ 85%`, `IoU ≥ 0.70`), plus parametric `hard` splits (`statement_hard.json`, `invoice_hard.json`).*

### Tier 2 — Mutation Robustness ("Code Verifies" Gate)

Seeded LLM-class corruptions injected into oracle extractions (`45` runs across `8` operators, [`eval/reports/mutations_scorecard.md`](eval/reports/mutations_scorecard.md)):

- **Critical-Error Detection Recall:** **100.0%** (`33/33` caught across `flip_digit`, `swap_columns`, `drop_row`, `duplicate_row`, `fabricate_row`, `perturb_total`; CI gate ≥ 95%)
- **Error Localization Rate:** **81.8%** (`100%` pointer/row localization on `flip_digit`, `swap_columns`, `drop_row`, `fabricate_row`, `perturb_total`)
- **Clean-Control False Positives:** **0** (CI gate = 0)

### Tier 3 — Live Multi-Page Bank Statement Model Comparison (`e2e`)

End-to-end API → Worker → Provider runs on two sanitized 2-page Scotiabank statements (`ds_demo_statements_e2e`, `17` transactions each; non-gating):

| Provider / Model | Mean Extraction Acc. | `case_stmt_aug_2026` | `case_stmt_nov_2024` | Latency Range | Guardrail Outcome |
| :--- | :---: | :--- | :--- | :---: | :--- |
| `openrouter/nvidia/nemotron-3.5-super-vl:free` | **89.9%** | `100.0%` · Validation `PASS` · `0` pending | `79.8%` · Validation `PASS` · `0` pending | 98.0–112.5 s | Clean extraction auto-passed `aug_2026`; `nov_2024` surfaced for review |
| `cohere/command-a-03-2025` | **84.8%** | `97.1%` · `FAIL (balance_chain, summary_totals)` · `4` pending | `72.5%` · `FAIL (summary_totals)` · `10` pending | **13.8–31.7 s** | **100%** of column-swap/totals errors caught & routed to HITL |
| `cohere/command-a-plus-05-2026` | **78.4%** | `77.0%` · Validation `PASS` · `31` pending | `79.8%` · Validation `PASS` · `0` pending | 54.3–74.7 s | `31` low-confidence/unlinked pointers flagged in Review Queue |

*Key takeaway: `command-a-03-2025` ran **3.5–7× faster** than `nemotron-3.5-super-vl:free` while reaching `97.1%` on `aug_2026`; when it misclassified incoming deposits as withdrawals, deterministic `balance_chain` and `summary_totals` checks blocked ERP export and isolated the exact rows for human repair.*

## Tour

| | |
|---|---|
| ![Review workspace](docs/snaps/review-workspace.png)<br>**Review workspace**: synchronized PDF/JSON with local re-alignment | ![Pipeline](docs/snaps/langgraph-dag.png)<br>**Live pipeline DAG** over PostgreSQL LISTEN/NOTIFY |
| ![Dashboard](docs/snaps/dashboard.png)<br>**Operations dashboard**: throughput, STP rate, cost, latency | ![Tracing](docs/snaps/jaeger-tracing.png)<br>**Distributed traces** across API, worker, Postgres, LLM calls |

Full 4-minute walkthrough: [YouTube](https://youtu.be/iEs6ODx1hXg)

---

## Key Capabilities

- **Dual-SLA Processing (`realtime` & `batch`):**
  - **Realtime mode:** Executes the full 7-stage LangGraph pipeline (`ingest → geometry → classify → extract → align → validate → hitl_gate`) immediately.
  - **Batch mode (~50% token discount):** Runs Phase 1 (`ingest → geometry → classify`), submits collected documents asynchronously to OpenAI (`/v1/batches`), Anthropic (`/v1/messages/batches`), or Google Gemini Batch APIs, polls via non-blocking queue rescheduling, repairs malformed items on demand, and resumes Phase 2 (`align → validate → hitl_gate`).
- **Deterministic Post-Hoc PDF Alignment & Provenance:**
  - Header-driven `GeometryIndex` (built on `pdfplumber`, zero AGPL dependencies) extracts upright words, lines, segments, tables, and key-value blocks.
  - Monotone DP sequence alignment and scored scalar matching link every extracted JSON pointer to physical PDF word IDs and bounding rectangles—kept decoupled in a `ProvenanceMap` sidecar.
- **Deterministic Domain Validation:**
  - Arithmetic balance-chain verification, summary totals reconciliation, chronology checks, and line-item math validation run deterministically in `fidp_core`.
- **Operations & Analytics Dashboard (`/`):**
  - Real-time KPIs (processed volume, 24h throughput, Straight-Through Processing rate, pending review backlog, failed runs, queue depth, and worker heartbeat health).
  - Needs-attention triage feed, 7-day LLM cost/token SVG charts, per-stage median/p95 latency bars, correction hotspots, and recent audit trail.
- **Interactive Review Workspace (`/documents/:id`):**
  - Synchronized PDF.js viewport (with multi-line provenance highlights and manual word-to-pointer linking), Monaco JSON editor (with live pointer mapping, validation squiggles, and local re-alignment), keyboard-driven Review Queue (`J`/`K`/`C`/`E`/`1–4`), Pipeline DAG visualizer (live SSE via PostgreSQL `LISTEN/NOTIFY`), and optimistic-concurrency version diffing.
- **Multi-User Auth, RBAC & Multi-Tenant Isolation:**
  - `scrypt` password hashing, HMAC-SHA256 JWTs + `HttpOnly` session cookies (`fidp_session`), `admin` / `reviewer` / `viewer` roles, optional `org_id` team scoping, tenant-filtered SSE streams, and Fernet-encrypted API key vault.
- **Multi-Profile Exports (`json`, `csv`, `xlsx`):**
  - **Clean ERP JSON (`profile="clean"`):** Outputs only `document_info` and `extraction` with internal metadata stripped.
  - **Full Audit Archive JSON (`profile="audit"`):** Outputs the full `ExtractionResult` envelope with validation checks, human corrections, approvals, and optional PDF provenance rects.
  - Multi-sheet **XLSX** and sectioned **CSV** exports.
- **Two-Tier Air-Gap-Safe Observability:**
  - Tier 1 in-DB operational ledger (`llm_calls`) records both successful and failed LLM invocations with reasoning traces, token counts, and W3C `trace_id`/`span_id`.
  - Tier 2 optional OpenTelemetry OTLP export for API and worker spans (strictly no-op when unconfigured; LangSmith disabled by default).

---

## Repository Structure

```text
fidp/
├── packages/
│   ├── contracts/          # fidp_contracts: Pydantic v2 wire models & JSON Schema source of truth
│   └── core/               # fidp_core: GeometryIndex, aligner, validators, review queue, cost math
├── apps/
│   ├── api/                # fidp_api: FastAPI service, worker daemon, LangGraph runner, DB & providers
│   └── web/                # fidp-web: React + Vite + TypeScript + Monaco + PDF.js + React Flow UI
├── eval/                   # fidp_eval: Synthetic PDF generator & alignment/extraction benchmark harness
├── scripts/                # Schema export, license check, dev scripts, DB inspection
├── docs/                   # Architecture deep dive, ADRs, doctype & deployment guides
└── docker-compose.yml      # PostgreSQL 17, storage initializer, API, worker, and Nginx web frontend
```

---

## Quick Start (Local Development)

### Prerequisites
- Python **3.13+** with [`uv`](https://docs.astral.sh/uv/)
- Node.js **22+** and `npm`
- Docker & Docker Compose (for PostgreSQL 17)

### 1. Start PostgreSQL & Install Dependencies
```bash
docker compose up -d postgres
uv sync --all-packages --dev
cd apps/web && npm ci && cd ../..
```

### 2. Initialize & Seed the Database
```bash
uv run python -m fidp_api.db.seed
```

### 3. Run API, Worker, and Web Dev Server (3 terminals)
```bash
# Terminal 1: FastAPI backend (port 8000)
uv run uvicorn fidp_api.main:app --host 0.0.0.0 --port 8000 --reload

# Terminal 2: Background worker (use FIDP_USE_FAKE_LLM=true for zero-network local testing)
FIDP_USE_FAKE_LLM=true uv run python -m fidp_api.worker

# Terminal 3: React frontend (port 5173, proxies /api -> localhost:8000)
cd apps/web && npm run dev
```
Open `http://localhost:5173`.

---

## Verification & Contract Parity

Run these commands before committing changes:

```bash
# 1. Regenerate & verify Pydantic -> JSON Schema -> TypeScript parity
uv run python scripts/export_json_schema.py build/contracts.schema.json
npx json-schema-to-typescript -i build/contracts.schema.json -o apps/web/src/lib/contracts.d.ts --unreachableDefinitions
uv run python scripts/export_json_schema.py --check

# 2. Backend lint, strict typing, import layering & test suite
uv run ruff format --check . && uv run ruff check .
uv run mypy --strict packages/contracts packages/core apps/api eval
uv run lint-imports
uv run pytest

# 3. Frontend lint, typecheck & production build
cd apps/web && npm run lint && npx tsc --noEmit && npm run build
```