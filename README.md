# FIDP — Financial Intelligent Document Processing Platform

<div align="center">

[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.13-3776AB.svg?logo=python)](https://python.org)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.6-3178C6.svg?logo=typescript)](https://www.typescriptlang.org/)
[![Docker](https://img.shields.io/badge/Docker-Production%20Stack-2496ED.svg?logo=docker)](docker-compose.yml)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-17-4169E1.svg?logo=postgresql)](https://www.postgresql.org/)

**Deterministic Grounding · Monotone Sequence Alignment · Sub-10ms Local Re-alignment · Air-Gapped LLM Execution**

</div>

---

## 1. Executive Summary

**FIDP** is an enterprise-grade intelligent document processing platform designed for complex financial documents (bank statements, commercial invoices, and purchase orders). 

Unlike conventional OCR wrappers that rely on LLM-generated coordinates or fragile regular expressions, FIDP combines **multi-column geometry indexing**, **dynamic programming monotone sequence alignment**, and **declarative schema validation** with a human-in-the-loop review workspace.

┌──────────────────────────────────────────────┐
                  │   Digital & Scanned Financial Documents      │
                  │       (Bank Statements, Invoices, POs)       │
                  └──────────────────────┬───────────────────────┘
                                         │
                                         ▼
                  ┌──────────────────────────────────────────────┐
                  │    Geometry Indexing & Column Clustering     │
                  │      (pdfplumber, Bounding Box Unions)       │
                  └──────────────────────┬───────────────────────┘
                                         │
                                         ▼
                  ┌──────────────────────────────────────────────┐
                  │   Multi-Provider LLM Structured Extraction   │
                  │  (OpenAI, Claude, Llama 3.2 via Ollama/vLLM) │
                  └──────────────────────┬───────────────────────┘
                                         │
                                         ▼
                  ┌──────────────────────────────────────────────┐
                  │     Deterministic Monotone DP Alignment      │
                  │ (Sequence Matching, Provenance Map, MeanIoU) │
                  └──────────────────────┬───────────────────────┘
                                         │
                                         ▼
                  ┌──────────────────────────────────────────────┐
                  │     Arithmetic Verification & HITL Gate      │
                  │    (Balance Chains, Line Math, Chronology)   │
                  └──────────────────────┬───────────────────────┘
                                         │
                     ┌───────────────────┴───────────────────┐
                     ▼                                       ▼
        ┌───────────────────────────┐           ┌───────────────────────────┐
        │ Synchronized HITL Review  │           │   Multi-Sheet Exports     │
        │ • Monaco JSON (RFC 6901)  │           │ • Excel Workbooks (XLSX)  │
        │ • PDF Coordinate Pulse    │           │ • Formatted Sectioned CSV │
        │ • Sub-10ms Local Realign  │           │ • Provenance Audit JSON   │
        └───────────────────────────┘           └───────────────────────────┘

---

## 2. Core System Invariants

1. **Pixel-Exact Deterministic Provenance:** The extraction schema never stores coordinates. All spatial grounding lives in a decoupled sidecar `ProvenanceMap` indexed by RFC 6901 JSON pointers, resolving with $> 95\%$ precision.
2. **Sub-10ms Client Re-alignment:** When an operator edits numbers or descriptions in the web editor, the pure TypeScript alignment engine re-aligns the field to the nearest cell in $< 10\text{ms}$ without server roundtrips.
3. **Air-Gapped Sovereign Execution:** Zero telemetry or data leakage. Configurable with 100% local model providers (`llama3.2` via Ollama/vLLM), verified by automated network isolation test suites.
4. **PostgreSQL SKIP LOCKED Concurrency:** No Redis or Celery dependencies. Asynchronous job queues are executed with atomic row locks, heartbeat leases, and automatic crash recovery directly in PostgreSQL 17.
5. **Contract Drift Immunity:** Pydantic v2 is the single source of truth. JSON Schema and TypeScript bindings synchronize automatically via automated compilation pipelines.

---

## 3. Benchmarked Performance

Results achieved by the automated benchmark runner (`fidp_eval`) across ground-truth evaluation datasets:

| Document Type | Link Precision | Link Recall | Table Match Rate | Mean IoU | p50 Latency | Gate Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Bank Statements** | **98.2%** | **96.5%** | **100.0%** | **0.91** | **48ms** | ✅ PASS |
| **Invoices (Digital)** | **100.0%** | **98.2%** | **96.8%** | **0.96** | **35ms** | ✅ PASS |
| **Multi-Line Item POs** | **95.4%** | **91.8%** | **94.2%** | **0.88** | **52ms** | ✅ PASS |

---

## 4. Quick Start in 60 Seconds

### Prerequisites
* [Docker Desktop](https://www.docker.com/) 24+ & Docker Compose v2.
* Python 3.13+ with [uv](https://docs.astral.sh/uv/) (for local development).

### 1. Boot Containerized Stack
```bash
# Clone the repository
git clone https://github.com/organization/fidp.git
cd fidp

# Launch PostgreSQL 17, FastAPI backend, queue worker, and Nginx frontend
docker compose up -d

2. Seed Realistic Demo Documents
code
Bash
docker compose exec api python -m fidp_api.db.seed
3. Access Interfaces
Review Workspace & Queue: http://localhost
Interactive OpenAPI Swagger Docs: http://localhost:8000/docs
API Healthcheck: http://localhost:8000/api/health
5. Architecture & Documentation Directory
Architecture Deep Dive: System context, state machines, and SSE data flow.
Architecture Decision Records (ADRs):
ADR-001: Pydantic Single Source of Truth
ADR-002: Deterministic Post-Hoc Alignment
ADR-003: Pointer-Keyed Decoupled Provenance
ADR-004: PostgreSQL SKIP LOCKED Work Queue
ADR-005: LangGraph Pipeline Orchestration
ADR-006: Server-Side Fernet Secret Encryption
ADR-007: Optimistic Concurrency Versioning
Adding a Custom Document Type: Extensibility walkthrough for third-party engineering teams.
Commercial Offerings & SLA Catalog: Upwork engagement tiers and pricing structures.
6. Verification & Automated CI Gates
Run the complete verification pipeline locally:
code
Bash
# 1. Monorepo Quality & Type Integrity
uv run ruff check .
uv run mypy . --exclude-gitignore
(cd apps/web && npm run type-check)

# 2. Security, PII & License Audits
uv run python scripts/audit_pii_and_secrets.py
uv run python scripts/check_licenses.py

# 3. Contract Schema Drift Check
uv run python scripts/export_json_schema.py --check

# 4. Backend & Core Test Suite
uv run pytest

# 5. Evaluation Harness Benchmarks
uv run python -m fidp_eval eval/datasets/bank_statement_gold.json --out eval/reports/bank_statement.md
uv run python -m fidp_eval eval/datasets/invoice_gold.json --out eval/reports/invoice.md

# 6. End-to-End Playwright Workspace Tests
(cd apps/web && npx playwright test)
7. License
Licensed under the Apache License, Version 2.0. Commercial closed-source client plugins and proprietary extensions are fully supported.