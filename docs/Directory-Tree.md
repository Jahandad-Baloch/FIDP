# Project Progress & Development Status Report

**Project:** Financial Intelligent Document Processing (FIDP)  
**Release Target:** v1.0 (Open-Core Self-Hosted Edition)  
**Status Date:** Late October 2026  
**Current Phase:** Transitioning from Milestone 1, 2, & 3 Completion to reviewing the progress.

---

### 1. Executive Summary

FIDP is an open-core, self-hosted web application that extracts structured, schema-validated JSON from native financial PDFs (starting with bank statements and invoices) and establishes deterministic, word-level bidirectional provenance links back to source PDF coordinates.

Development has successfully completed:
1. **Milestone 1 (Contracts, Scaffolding & Container Stack):** Pydantic v2 schemas, automated JSON Schema and TypeScript generation, strict type-checking, multi-stage Docker builds, CI workflows, and a healthy 4-container Docker Compose stack running PostgreSQL 17.
2. **Milestone 2 (Geometry Index & Alignment Engine):** Word/line/segment layout extraction via `pdfplumber`, dynamic column role clustering, DP-based sequence row alignment, pointer-keyed provenance mapping, and deterministic validation (bank statements and invoices).
3. **Milestone 3: Backend Pipeline** | Asynchronous intake, queue worker, LangGraph pipeline, SSE streaming, HITL gate. | **READY FOR EXECUTION** | Execution plan detailed. Worker harness and entrypoint scaffolding created. Next: Alembic migrations, local storage, and graph runner.

The project is currently focused on reviewing the progress, making necessary corrections, alignment between modules and running the tests.

## Directory Tree
```
├── README.md
├── apps
│   ├── api
│   │   ├── Dockerfile
│   │   ├── alembic.ini
│   │   ├── migrations
│   │   │   ├── README
│   │   │   ├── env.py
│   │   │   ├── script.py.mako
│   │   │   └── versions
│   │   │       └── 0001_initial_schema.py
│   │   ├── pyproject.toml
│   │   ├── src/fidp_api
│   │   │   ├── __init__.py
│   │   │   ├── db
│   │   │   │   ├── __init__.py
│   │   │   │   ├── base.py
│   │   │   │   ├── mapping.py
│   │   │   │   ├── models.py
│   │   │   │   ├── queue.py
│   │   │   │   ├── repositories
│   │   │   │   │   ├── __init__.py
│   │   │   │   │   ├── artifacts.py
│   │   │   │   │   ├── documents.py
│   │   │   │   │   └── results.py
│   │   │   │   ├── session.py
│   │   │   │   └── usage.py
│   │   │   ├── dependencies.py
│   │   │   ├── main.py
│   │   │   ├── pipeline
│   │   │   │   ├── audit.py
│   │   │   │   ├── context.py
│   │   │   │   ├── nodes.py
│   │   │   │   └── runner.py
│   │   │   ├── providers
│   │   │   │   ├── __init__.py
│   │   │   │   ├── base.py
│   │   │   │   ├── fake.py
│   │   │   │   ├── openai_compatible.py
│   │   │   │   └── retry.py
│   │   │   ├── routers
│   │   │   │   ├── documents.py
│   │   │   │   ├── events.py
│   │   │   │   ├── results.py
│   │   │   │   └── runs.py
│   │   │   ├── security.py
│   │   │   ├── settings.py
│   │   │   ├── storage.py
│   │   │   └── worker.py
│   │   └── tests
│   │       ├── test_backend.py
│   │       ├── test_m3_e2e.py
│   │       ├── test_pipeline.py
│   │       ├── test_providers.py
│   │       ├── test_queue_resilience.py
│   │       └── test_storage_and_repositories.py
│   └── web
│       ├── Dockerfile
│       ├── README.md
│       ├── index.html
│       ├── nginx.conf
│       ├── package-lock.json
│       ├── package.json
│       ├── public
│       │   ├── favicon.svg
│       │   └── icons.svg
│       ├── src
│       │   ├── App.css
│       │   ├── App.tsx
│       │   ├── assets
│       │   ├── components
│       │   ├── index.css
│       │   ├── lib
│       │   │   ├── contracts.d.ts
│       │   │   ├── flowGraph.ts
│       │   │   ├── provenance.ts
│       │   │   ├── rekey.ts
│       │   │   ├── review.ts
│       │   │   ├── schemas.ts
│       │   │   ├── selection.ts
│       │   │   └── types.ts
│       │   └── main.tsx
│       ├── tsconfig.app.json
│       ├── tsconfig.json
│       ├── tsconfig.node.json
│       └── vite.config.ts
├── data/artifacts
├── docker-compose.yml
├── docs
├── eval
│   ├── pyproject.toml
│   ├── src/fidp_eval
│   │   ├── __init__.py
│   │   ├── __main__.py
│   │   ├── report.py
│   │   ├── runner.py
│   │   ├── score.py
│   │   └── synthetic
│   │       ├── __init__.py
│   │       ├── generator.py
│   │       └── statement.py
│   └── tests
│       ├── test_aligner_e2e.py
│       └── test_geometry_index.py
├── packages
│   ├── contracts
│   │   ├── fixtures
│   │   │   ├── private
│   │   │   │   ├── bank_statement
│   │   │   │   └── invoices
│   │   │   └── public
│   │   │       ├── bank_statement/digital
│   │   │       └── invoices
│   │   │           ├── digital
│   │   │           └── scanned
│   │   ├── generated
│   │   ├── pyproject.toml
│   │   ├── src/fidp_contracts
│   │   │   ├── __init__.py
│   │   │   ├── alignment.py
│   │   │   ├── artifacts.py
│   │   │   ├── audit.py
│   │   │   ├── catalog.py
│   │   │   ├── common.py
│   │   │   ├── doctypes
│   │   │   │   ├── __init__.py
│   │   │   │   ├── bank_statement.py
│   │   │   │   ├── base.py
│   │   │   │   ├── export.py
│   │   │   │   ├── invoice.py
│   │   │   │   └── registry.py
│   │   │   ├── documents.py
│   │   │   ├── errors.py
│   │   │   ├── evaluation.py
│   │   │   ├── layout.py
│   │   │   ├── llm.py
│   │   │   ├── pipeline
│   │   │   │   ├── __init__.py
│   │   │   │   ├── jobs.py
│   │   │   │   ├── kinds.py
│   │   │   │   ├── runs.py
│   │   │   │   └── state.py
│   │   │   ├── provenance.py
│   │   │   ├── py.typed
│   │   │   ├── results.py
│   │   │   ├── settings.py
│   │   │   ├── testing.py
│   │   │   ├── views.py
│   │   │   └── webhooks.py
│   │   └── tests
│   │       └── test_contracts.py
│   └── core
│       ├── pyproject.toml
│       ├── src/fidp_core
│       │   ├── __init__.py
│       │   ├── aligner
│       │   │   ├── __init__.py
│       │   │   ├── engine.py
│       │   │   ├── forms.py
│       │   │   ├── realign.py
│       │   │   ├── rows.py
│       │   │   ├── scalars.py
│       │   │   └── view.py
│       │   ├── cost.py
│       │   ├── doctypes
│       │   │   ├── __init__.py
│       │   │   ├── bank_statement.py
│       │   │   ├── exports.py
│       │   │   └── invoice.py
│       │   ├── geometry
│       │   │   ├── __init__.py
│       │   │   ├── geometry_index.py
│       │   │   └── layout_adapter.py
│       │   ├── pipeline_catalog.py
│       │   ├── pointers.py
│       │   ├── py.typed
│       │   ├── result_migrations.py
│       │   ├── review.py
│       │   ├── validation
│       │   │   ├── __init__.py
│       │   │   ├── bank_statement.py
│       │   │   └── invoice.py
│       │   └── webhook_signing.py
│       └── tests
│           ├── fixtures
│           │   ├── synthetic_index.json
│           │   ├── synthetic_layout.json
│           │   └── synthetic_statement.pdf
│           ├── test_layout_adapter.py
│           ├── test_review.py
│           ├── test_validation_bank_statement.py
│           └── test_validation_invoice.py
├── pyproject.toml
├── scripts
│   └── export_json_schema.py
└── uv.lock

56 directories, 173 files
```

## UV fidp-workspace
```
├── fidp-api
│   ├── alembic
│   ├── anthropic
│   ├── cryptography
│   ├── fastapi
│   ├── fidp-contracts
│   ├── fidp-core
│   ├── langgraph16
│   ├── openai
│   ├── psycopg[binary]
│   ├── pydantic
│   ├── pydantic-settings
│   ├── python-multipart
│   ├── sqlalchemy5
│   ├── sse-starlette
│   └── uvicorn[standard]
├── fidp-contracts
│   └── pydantic
├── fidp-core
│   ├── fidp-contracts
│   ├── pdfplumber
│   ├── pydantic
│   └── rapidfuzz
├── fidp-eval
│   ├── fidp-contracts
│   ├── fidp-core
│   ├── reportlab1
│   └── types-reportlab0.20261008
├── import-linter (group: dev)
│   ├── click
│   ├── grimp
│   ├── rich
│   └── typing-extensions
├── mypy0 (group: dev)
│   ├── ast-serialize
│   ├── librt
│   ├── mypy-extensions
│   ├── pathspec1
│   └── typing-extensions
├── pytest1 (group: dev)
│   ├── iniconfig
│   ├── packaging
│   ├── pluggy
│   └── pygments
├── pytest-asyncio0 (group: dev)
│   └── pytest
└── ruff (group: dev)
fidp-eval
fidp-core
fidp-contracts
fidp-api
```