# Milestone 7: Evaluation, Documentation, Security Hardening & Packaging

---

### 1. Strategic Context & Final Position

Across **Milestones 1 through 6**, the core components of FIDP were built, tested, and integrated:
* **M1 (Contracts & Scaffolding):** Monorepo structure, strict Pydantic v2 data models, OpenAPI auto-generation, TypeScript synchronization, and multi-container Docker orchestration (`postgres:17-alpine`, `fidp_api`, `fidp_worker`, `fidp_web`).
* **M2 (Geometry & Alignment):** Layout index extraction via `pdfplumber`, RapidFuzz-assisted string and amount parsing, monotone sequence alignment, coordinate transforms, and deterministic provenance linking.
* **M3 (Backend Pipeline):** Asynchronous work queues via PostgreSQL `SKIP LOCKED`, multi-provider LLM abstraction with schema retry loops, validation pipelines, and HITL gate interrupts.
* **M4 (Frontend Workspace):** Synchronized split-pane review interface (`PdfViewport` $\leftrightarrow$ `MonacoJsonEditor`), bidirectional focus targeting, candidate cycling, keyboard triage shortcuts, and optimistic concurrency (HTTP 409) conflict resolution.
* **M5 (Queue, Settings & Pipeline Graph):** Operational triage dashboard, multi-file intake dropzone, server-side encrypted credentials vault, real-time SSE event reconnection, and interactive React Flow pipeline DAG execution visualizer.
* **M6 (Multi-Type Extensibility & Invoices):** Plugin architecture proving zero-core-change extensibility for line-item tables (`InvoiceExtraction`, `INVOICE_PROFILE`, multi-sheet Excel/CSV exports).

**Milestone 7 is the final delivery milestone.** Its purpose is to transition FIDP from a functioning feature set into a hardened, production-ready, benchmarked, and commercialized system that fulfills both the **Open-Core GitHub showcase** and the **Upwork service catalog offering**.

```
                           MILESTONE 7: PRODUCTION HARDENING & SYSTEM CLOSURE
                           
  ┌────────────────────────────────────────────────────────────────────────────────────────┐
  │                         Comprehensive Benchmarking & Eval CLI                          │
  │     (Bank Statements & Invoices against Synthetic & Public Gold Standards)            │
  └───────────────────────────┬────────────────────────────────┬───────────────────────────┘
                              │                                │
            1. Precision &    │                                │ 2. Security, PII &
               Recall Metrics │                                │    License Compliance
                              ▼                                ▼
       ┌───────────────────────────────┐              ┌───────────────────────────────┐
       │   Automated Benchmark Suite   │              │   Hardening & Verification    │
       │                               │              │                               │
       │ • Precision, Recall, Mean IoU │              │ • PII sanitization in fixtures│
       │ • Regression guard in CI      │              │ • Outbound network isolation  │
       │ • Markdown scorecard generator│              │ • License compatibility audit │
       │ • Confusion matrix on twins   │              │ • Secret leaks & Fernet audit │
       └───────────────────────────────┘              └───────────────────────────────┘
                                      ▲                ▲
                                      │                │
                        3. Developer  │                │ 4. Portfolio Showcase
                           Experience │                │    & Service Packaging
                                ┌─────┴────────────────┴─────┐
                                │ Documentation & Packaging  │
                                │                            │
                                │ • Production README & GIFs │
                                │ • Complete ADR collection  │
                                │ • doctypes/_template kit   │
                                │ • Upwork 3-tier catalog    │
                                └────────────────────────────┘
```

**M7 Exit Criteria:**
1. **Benchmark Verification:** Automated CLI benchmark (`python -m fidp_eval`) executes across bank-statement and invoice evaluation sets, verifying $\ge 95\%$ link precision on exact links, $\ge 90\%$ overall coverage, and generating a standardized Markdown scorecard with zero CI regressions.
2. **Security & Privacy Cleanliness:** Automated test suites verify that real customer PII is excluded from git tracking, master keys and provider credentials cannot leak to logs or client bundles, and dependencies contain zero restrictive (AGPL) licenses.
3. **Architecture Documentation & Plugin Walkthrough:** A comprehensive suite of Architecture Decision Records (ADRs) covers all core technical decisions, accompanied by a documented `doctypes/_template` walkthrough for adding third-party document types in $\le 2$ working days.
4. **Commercial Packaging:** Upwork service offering documentation defines clear deliverables, scope boundaries, and SLA estimates across Basic, Standard, and Premium tiers.

---

### 2. Architectural Guardrails for Milestone 7

Before completing the milestone deliverables, enforce the following constraints:

1. **No Proprietary Data in Version Control (NFR-SEC-8):**  
   The repository must never contain real personal or banking data. All evaluation datasets and CI fixtures must be synthetic or derived from verified public domain datasets (`packages/contracts/fixtures/public/`). Private fixtures must remain strictly excluded via `.gitignore`.
2. **Zero Plaintext Key Exposure (NFR-SEC-1):**  
   All tests, logs, and error responses must be audited. Neither the Fernet master key nor provider API keys may appear in API traces, log buffers, or client-side storage.
3. **Decoupled Evaluation Engine:**  
   The evaluation package (`eval/src/fidp_eval`) must depend only on `fidp_contracts` and `fidp_core`. It must not import `fidp_api` or enforce database access, allowing headless evaluation in air-gapped or CI environments.
4. **Reproducible Container Initialization (NFR-DEP-1):**  
   A fresh clone running `docker compose up -d` must achieve a healthy state and hydrate synthetic demo documents in $\le 10$ minutes without manual database intervention.

---

### 3. Milestone 7 Work Packages

#### Work Package 1: Evaluation Harness, Benchmark CLI & CI Quality Gates
*Objective: Solidify `fidp_eval` into an automated benchmarking CLI that evaluates alignment, provenance, and extraction accuracy across all document types, establishing an automated CI quality gate.*

1. **Task 1.1: Automated Benchmark Dataset Hydration (`eval/src/fidp_eval/synthetic/`)**
   * Unify synthetic generators for bank statements (`statement.py`) and invoices (`invoice.py`).
   * Add parameterized noise generation: wrap descriptions, duplicate line-item amounts, omitted dates, and multi-currency formats (`CAD`, `USD`, `EUR`).
   * Generate frozen evaluation datasets committed to `eval/datasets/` (`bank_statement_gold.json`, `invoice_gold.json`).
2. **Task 1.2: Standardized Scorecard Generator (`eval/src/fidp_eval/report.py`)**
   * Generate GitHub-flavored Markdown scorecards detailing:
     * Link precision, recall, coverage, and mean IoU.
     * Breakdown by field type (`amount`, `date`, `text`, `id`, `object`).
     * Arithmetic validation pass rates (balance chains, summary reconciliations, line-item math).
     * Execution latency percentiles (p50, p95).
3. **Task 1.3: CI Regression Gate (`eval/tests/test_benchmark_regression.py`)**
   * Implement automated regression tests:
     * Fail CI if link precision drops below $98\%$ on exact matches or $95\%$ overall on bank statements.
     * Fail CI if invoice line-item match rate drops below $90\%$.
     * Fail CI if arithmetic validation fails on synthetic ground-truth sets.
4. **Task 1.4: Evaluation CLI Entrypoint (`eval/src/fidp_eval/__main__.py`)**
   * Support execution commands:
     ```bash
     uv run python -m fidp_eval eval/datasets/bank_statement_gold.json --out eval/reports/bank_statement.md
     uv run python -m fidp_eval eval/datasets/invoice_gold.json --iou 0.5 --json eval/reports/invoice.json
     ```

---

#### Work Package 2: Security Hardening, PII Sanitization & License Compliance
*Objective: Verify all security and privacy invariants (NFR-SEC-1 through NFR-SEC-8), prevent PII/secret leaks, and enforce license compatibility.*

1. **Task 2.1: Automated PII & Secret Leak Detection (`scripts/audit_pii_and_secrets.py`)**
   * Implement pre-commit and CI scanner checking all tracked files for:
     * High-entropy strings and raw API keys (`sk-proj-*`, `ghp_*`, private keys).
     * Hardcoded real names, addresses, credit card numbers, and banking transit numbers.
     * Verification that `packages/contracts/fixtures/private/` remains untracked.
2. **Task 2.2: Outbound Network & Air-Gap Verification Test (`apps/api/tests/test_airgap.py`)**
   * Implement an integration test simulating a local OpenAI-compatible provider (e.g., Ollama):
     * Intercept and record all outbound socket requests during an end-to-end extraction and alignment run.
     * Assert that zero network traffic exits to third-party endpoints (OpenAI, Anthropic, Google) when configured for local execution.
3. **Task 2.3: Dependency License Compliance Audit (`scripts/check_licenses.py`)**
   * Audit all Python dependencies (`uv.lock`) and Node.js modules (`apps/web/package.json`):
     * Verify no copyleft or viral licenses (specifically AGPL, GPL v3) are present in the core or runtime containers.
     * Ensure compatibility with commercial, closed-source client extensions (Apache-2.0, MIT, BSD-3-Clause allowed).

---

#### Work Package 3: Plugin Extensibility Framework (`doctypes/_template`)
*Objective: Finalize the document type plugin system to allow third-party engineers to add new financial document types within 2 working days.*

1. **Task 3.1: Plugin Template Architecture (`packages/core/src/fidp_core/doctypes/_template/`)**
   * Provide a clean, standalone template directory containing:
     * `schema.py`: Typed Pydantic payload models and extraction envelope.
     * `profile.py`: Declarative `LayoutProfile` with `ArrayBinding`, `ScalarBinding`, and regex anchor patterns.
     * `validation.py`: Arithmetic checks and structural invariants returning `ValidationReport`.
     * `exports.py`: Default CSV and XLSX column mappings.
     * `descriptor.py`: Frontend UI hints, localized field labels, and entity array descriptors.
2. **Task 3.2: Developer Walkthrough & Guide (`docs/Adding-A-New-Document-Type.md`)**
   * Write an end-to-end engineering guide explaining:
     * How to define table geometry rules and column anchors.
     * How to bind monotonic sequence matching for repeating line items.
     * How to register schema migrations (`result_migrations.py`) when schemas evolve.
     * How to add synthetic generator fixtures and verify them with `fidp_eval`.

---

#### Work Package 4: Architecture Documentation & Decision Records (ADRs)
*Objective: Document all architectural choices, technical trade-offs, and design rationales to support client technical due diligence and code maintainability.*

1. **Task 4.1: Architecture Decision Records (`docs/adr/`)**
   * Commit standardized ADRs covering key architectural inflection points:
     * `ADR-001: Pydantic as Single Source of Truth for Database and Frontend Contracts`
     * `ADR-002: Deterministic Post-Hoc Alignment vs. Native LLM Bounding Box Generation`
     * `ADR-003: Pointer-Keyed Decoupled Provenance Maps with Node Identity Stability`
     * `ADR-004: PostgreSQL SKIP LOCKED Work Queue vs. Redis/Celery Infrastructure`
     * `ADR-005: LangGraph Pipeline Orchestration with Explicit HITL Gate Interrupts`
     * `ADR-006: Server-Side Fernet Secret Encryption and Write-Only Key Management`
     * `ADR-007: Optimistic Concurrency Control (HTTP 409) for Document Versioning`
2. **Task 4.2: System Context & Data Flow Diagrams (`docs/Architecture-Deep-Dive.md`)**
   * Detailed diagrams documenting the multi-tier execution lifecycle:
     * Ingestion $\rightarrow$ Geometry Indexing $\rightarrow$ LLM Extraction $\rightarrow$ Monotone DP Alignment $\rightarrow$ HITL Gate $\rightarrow$ Export.
     * State transition lifecycle and event streaming architecture over PostgreSQL `NOTIFY` and SSE.

---

#### Work Package 5: Production Showcase, Portfolio README & Demo Packaging
*Objective: Build high-impact presentation assets, public demonstration workflows, and clear Upwork commercial service packages.*

1. **Task 5.1: Portfolio Showcase README (`README.md`)**
   * Comprehensive top-level documentation structured for technical evaluators and enterprise clients:
     * High-level value proposition and interactive architecture diagram.
     * Published benchmark results table (precision, recall, IoU across fixtures).
     * Embedded animated visual assets (GIF/WebM) demonstrating:
       1. PDF-to-JSON bidirectional sync and candidate cycling.
       2. Keyboard-driven review queue triage (J/K navigation, C confirm).
       3. Real-time React Flow DAG monitoring during active processing.
     * "Quick Start in 60 Seconds" using `docker compose up -d`.
2. **Task 5.2: Demo Data Seeder (`apps/api/src/fidp_api/db/seed.py`)**
   * Implement automated database seeder populating the development stack with realistic demo assets:
     * Preloaded bank statements and invoices across all pipeline statuses (`queued`, `processing`, `needs_review`, `approved`).
     * Pre-calculated provenance links, validation failures, and historical corrections.
3. **Task 5.3: Upwork Service Catalog Offering (`docs/Commercial-Offering-Catalog.md`)**
   * Structure the commercial service offerings across three clear delivery tiers:
     * **Tier 1 (Basic / Deployment & Evaluation):** Clean-slate deployment on client cloud/on-prem, configuration of private LLM keys, and baseline benchmark report on client document samples.
     * **Tier 2 (Standard / Custom Document Type Plugin):** Implementation of 1 custom document type (e.g., Purchase Orders, Utility Bills, Tax Forms), custom geometry adapter, validation checks, and multi-sheet export mappings.
     * **Tier 3 (Premium / Air-Gapped Enterprise Deployment):** Fully local air-gapped LLM deployment (vLLM/Ollama), bank-specific layout adapters, custom ERP/accounting webhook integrations, and high-volume tuning.

---

### 4. Milestone 7 Verification Gate: Automated Verification Suite

Milestone 7 is declared complete when the following end-to-end verification script passes cleanly in CI:

```bash
#!/usr/bin/env bash
set -euo pipefail

echo "=== FIDP Milestone 7 Verification Gate ==="

# 1. Monorepo Quality & Type Integrity
echo "--> 1. Running static analysis and type checks..."
uv run ruff check .
uv run ruff format --check .
uv run mypy . --exclude-gitignore
(cd apps/web && npm run type-check)

# 2. Security, PII & License Audit
echo "--> 2. Running security, PII and dependency license audits..."
uv run python scripts/audit_pii_and_secrets.py
uv run python scripts/check_licenses.py

# 3. Contract Drift Verification
echo "--> 3. Checking contract schema synchronization..."
uv run python scripts/export_json_schema.py --check

# 4. Backend & Core Test Suite
echo "--> 4. Executing backend and core test suites..."
uv run pytest -v

# 5. Full Evaluation Benchmark Suite
echo "--> 5. Running evaluation benchmarks..."
uv run python -m fidp_eval eval/datasets/bank_statement_gold.json --iou 0.5 --out eval/reports/bank_statement_scorecard.md
uv run python -m fidp_eval eval/datasets/invoice_gold.json --iou 0.5 --out eval/reports/invoice_scorecard.md
uv run pytest eval/tests/test_benchmark_regression.py

# 6. End-to-End Playwright Operator & Review Test
echo "--> 6. Executing Playwright E2E browser tests..."
(cd apps/web && npx playwright test)

# 7. Production Stack Initialization Check
echo "--> 7. Verifying clean containerized boot..."
docker compose down -v --remove-orphans
docker compose up -d
docker compose exec api curl -f http://localhost:8000/api/health
docker compose down

echo "=== Milestone 7 Verification Complete: System Hardened and Production Ready ==="
```

---

### 5. Final Execution Sequence

| Step | Action | Primary Output |
| :--- | :--- | :--- |
| **1** | Build Evaluation Benchmarks & Scorecard Generator | `fidp_eval` runner, scorecards, and regression tests in `eval/` |
| **2** | Implement Security, PII & License Auditing Scripts | `audit_pii_and_secrets.py`, `check_licenses.py`, air-gap tests |
| **3** | Finalize `doctypes/_template` & Plugin Documentation | Self-contained template kit and developer implementation guide |
| **4** | Author Architecture Decision Records (ADRs) | Standardized records for all core technical decisions in `docs/adr/` |
| **5** | Package Upwork Offerings, Demo Seeder & Showcase README | Production `README.md`, demo GIFs, and Upwork commercial catalog |
| **6** | Execute Full Verification Gate | Complete CI signoff across all backend, frontend, and benchmark suites |