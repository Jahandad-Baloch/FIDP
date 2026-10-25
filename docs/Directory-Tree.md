## Project Directory Tree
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
│   │   ├── pyproject.toml
│   │   ├── src/fidp_api
│   │   │   ├── __init__.py
│   │   │   ├── db
│   │   │   │   ├── __init__.py
│   │   │   │   ├── base.py
│   │   │   │   ├── mapping.py
│   │   │   │   ├── models.py
│   │   │   │   ├── queue.py
│   │   │   │   └── usage.py
│   │   │   ├── main.py
│   │   │   ├── providers
│   │   │   │   ├── __init__.py
│   │   │   │   └── base.py
│   │   │   ├── security.py
│   │   │   ├── settings.py
│   │   │   └── worker.py
│   │   └── tests
│   │       └── test_backend.py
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
│       │   │   ├── hero.png
│       │   │   ├── react.svg
│       │   │   └── vite.svg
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
├── build
│   ├── all-models.schema.json
│   └── contracts.schema.json
├── docker-compose.yml
├── docs
│   ├── Context-And-Navigation-Guide.md
│   ├── Directory-Tree.md
│   ├── Milestone-3-Backend-Pipeline.md
│   ├── PRD-FIDP.md
│   ├── Progress-And-Development-Status.md
│   └── model_catalog.md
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
│   │   │   │   │   ├── June_2023_Statement.pdf
│   │   │   │   │   └── May_2023_e-Statement.pdf
│   │   │   │   └── invoices
│   │   │   │       ├── Invoice-3266786091.pdf
│   │   │   │       └── vfsglobal_receipt_page1.pdf
│   │   │   └── public
│   │   │       ├── bank_statement/digital
│   │   │       │   ├── 19.jpg
│   │   │       │   ├── 43.jpg
│   │   │       │   ├── 7.jpg
│   │   │       │   └── 72.jpg
│   │   │       └── invoices
│   │   │           ├── digital
│   │   │           │   ├── amazon_invoice_fr.pdf
│   │   │           │   └── pdf-invoice-sample.pdf
│   │   │           └── scanned
│   │   │               ├── 00009.png
│   │   │               ├── 00011.jpg
│   │   │               └── tax invoice 2.jpg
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

51 directories, 146 files
