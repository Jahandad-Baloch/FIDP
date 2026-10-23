## Directory Structure
```
├── README.md
├── apps
│   ├── api
│   │   ├── pyproject.toml
│   │   ├── src
│   │   │   └── fidp_api
│   │   │       ├── __init__.py
│   │   │       ├── db
│   │   │       │   ├── __init__.py
│   │   │       │   ├── base.py
│   │   │       │   ├── mapping.py
│   │   │       │   ├── models.py
│   │   │       │   ├── queue.py
│   │   │       │   └── usage.py
│   │   │       ├── providers
│   │   │       │   ├── __init__.py
│   │   │       │   └── base.py
│   │   │       ├── security.py
│   │   │       └── settings.py
│   │   └── tests
│   │       └── test_backend.py
│   └── web
│       └── src
│           ├── components
│           └── lib
│               ├── contracts.d.ts
│               ├── flowGraph.ts
│               ├── provenance.ts
│               ├── rekey.ts
│               ├── review.ts
│               ├── schemas.ts
│               ├── selection.ts
│               └── types.ts
├── build
│   └── contracts.schema.json
├── docs
│   ├── MODEL_CATALOG.md
│   ├── PRD_FIDP.md
│   ├── data-models.md
│   ├── directory-tree.txt
│   ├── environment-setup.md
│   └── environment-setup1.md
├── eval
│   ├── pyproject.toml
│   ├── src
│   │   └── fidp_eval
│   │       ├── __init__.py
│   │       ├── __main__.py
│   │       ├── report.py
│   │       ├── runner.py
│   │       ├── score.py
│   │       └── synthetic
│   │           ├── __init__.py
│   │           └── statement.py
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
│   │   │       ├── bank_statement
│   │   │       │   └── digital
│   │   │       │       ├── 19.jpg
│   │   │       │       ├── 43.jpg
│   │   │       │       ├── 7.jpg
│   │   │       │       └── 72.jpg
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
│   │   ├── src
│   │   │   └── fidp_contracts
│   │   │       ├── __init__.py
│   │   │       ├── alignment.py
│   │   │       ├── artifacts.py
│   │   │       ├── audit.py
│   │   │       ├── catalog.py
│   │   │       ├── common.py
│   │   │       ├── doctypes
│   │   │       │   ├── __init__.py
│   │   │       │   ├── bank_statement.py
│   │   │       │   ├── base.py
│   │   │       │   ├── export.py
│   │   │       │   ├── invoice.py
│   │   │       │   └── registry.py
│   │   │       ├── documents.py
│   │   │       ├── errors.py
│   │   │       ├── evaluation.py
│   │   │       ├── layout.py
│   │   │       ├── llm.py
│   │   │       ├── pipeline
│   │   │       │   ├── __init__.py
│   │   │       │   ├── jobs.py
│   │   │       │   ├── kinds.py
│   │   │       │   ├── runs.py
│   │   │       │   └── state.py
│   │   │       ├── provenance.py
│   │   │       ├── results.py
│   │   │       ├── settings.py
│   │   │       ├── testing.py
│   │   │       ├── views.py
│   │   │       └── webhooks.py
│   │   └── tests
│   │       └── test_contracts.py
│   └── core
│       ├── pyproject.toml
│       ├── src
│       │   └── fidp_core
│       │       ├── __init__.py
│       │       ├── aligner
│       │       │   ├── __init__.py
│       │       │   ├── engine.py
│       │       │   ├── forms.py
│       │       │   ├── realign.py
│       │       │   ├── rows.py
│       │       │   ├── scalars.py
│       │       │   └── view.py
│       │       ├── cost.py
│       │       ├── doctypes
│       │       │   ├── __init__.py
│       │       │   ├── bank_statement.py
│       │       │   ├── exports.py
│       │       │   └── invoice.py
│       │       ├── geometry
│       │       │   ├── __init__.py
│       │       │   ├── geometry_index.py
│       │       │   └── layout_adapter.py
│       │       ├── pipeline_catalog.py
│       │       ├── pointers.py
│       │       ├── result_migrations.py
│       │       ├── review.py
│       │       ├── validation
│       │       │   ├── __init__.py
│       │       │   └── bank_statement.py
│       │       └── webhook_signing.py
│       └── tests
│           ├── fixtures
│           │   ├── synthetic_index.json
│           │   └── synthetic_statement.pdf
│           ├── test_layout_adapter.py
│           ├── test_review.py
│           └── test_validation_bank_statement.py
├── practice-scripts
│   ├── May_2023_e-Statement.pdf
│   ├── May_2023_e-Statement_raw_response.json
│   ├── bank_statement_schema.py
│   ├── extract_bank_statement.py
│   ├── nodes_prompt_instructions.py
│   └── prompt_instructions.py
├── prompt-ground.txt
├── pyproject.toml
├── scripts
│   ├── export_json_schema.py
│   ├── export_model_catalog.py
│   └── gen_model_catalog.py
└── uv.lock

48 directories, 123 files
```

## UV Tree
```
fidp-workspace v0.1.0
├── fidp-api v0.1.0
│   ├── anthropic v1.15.0
│   ├── cryptography v50.0.2
│   ├── fastapi v0.143.3
│   ├── fidp-contracts v0.1.0
│   ├── fidp-core v0.1.0
│   ├── langgraph v1.2.16
│   ├── openai v3.33.0
│   ├── psycopg[binary] v3.3.6
│   ├── pydantic v2.14.1
│   ├── pydantic-settings v2.16.1
│   ├── sqlalchemy v2.1.5
│   └── uvicorn[standard] v0.54.0
├── fidp-contracts v0.1.0
│   └── pydantic v2.14.1
├── fidp-core v0.1.0
│   ├── fidp-contracts v0.1.0 (*)
│   ├── pdfplumber v0.11.10
│   ├── pydantic v2.14.1
│   └── rapidfuzz v3.14.6
├── fidp-eval v0.1.0
│   ├── fidp-contracts v0.1.0 (*)
│   ├── fidp-core v0.1.0 (*)
│   └── reportlab v5.0.1
├── import-linter v2.15 (group: dev)
│   ├── click v8.5.0
│   ├── grimp v3.17
│   ├── rich v15.0.0
│   └── typing-extensions v4.16.0
├── mypy v2.4.0 (group: dev)
│   ├── ast-serialize v0.13.1
│   ├── librt v0.16.0
│   ├── mypy-extensions v1.1.0
│   ├── pathspec v1.1.1
│   └── typing-extensions v4.16.0
├── pytest v9.1.1 (group: dev)
│   ├── iniconfig v2.3.1
│   ├── packaging v26.3
│   ├── pluggy v1.7.0
│   └── pygments v2.21.0
├── pytest-asyncio v1.4.0 (group: dev)
│   └── pytest v9.1.1 (*)
└── ruff v0.17.1 (group: dev)
fidp-eval v0.1.0 (*)
fidp-core v0.1.0 (*)
fidp-contracts v0.1.0 (*)
fidp-api v0.1.0 (*)
(*) Package tree already displayed
```

## Sync and Verification
```bash
baloch@Baloch:~/projects/idp/fidp$ source .venv/bin/activate
(fidp-workspace) baloch@Baloch:~/projects/idp/fidp$ uv lock
Resolved 89 packages in 5ms
(fidp-workspace) baloch@Baloch:~/projects/idp/fidp$ uv sync --all-packages
Resolved 89 packages in 2ms
Checked 85 packages in 27ms
$ uv run python -c "import fidp_contracts, fidp_core, fidp_api, fidp_eval; print('ok')"
ok
$ uv run python scripts/export_json_schema.py build/contracts.schema.json
$ uv run ruff check --fix . && uv run ruff format .
Found 4 errors (4 fixed, 0 remaining).
1 file reformatted, 84 files left unchanged
$ uv run lint-imports

---------
Contracts
---------

Analyzed 102 files, 331 dependencies.
---------

Layering: api/eval -> core -> contracts KEPT
Contracts stay pure KEPT

Contracts: 2 kept, 0 broken.
$ uv run pytest
=== test session starts ===
platform linux -- Python 3.13.15, pytest-9.1.1, pluggy-1.7.0
rootdir: /home/baloch/projects/idp/fidp
configfile: pyproject.toml
testpaths: packages/contracts/tests, packages/core/tests, apps/api/tests, eval/tests
plugins: asyncio-1.4.0, anyio-4.15.1, langsmith-0.14.11
asyncio: mode=Mode.STRICT, debug=False, asyncio_default_fixture_loop_scope=None, asyncio_default_test_loop_scope=function
collected 63 items                                                                                                  

packages/contracts/tests/test_contracts.py [22%]
packages/core/tests/test_layout_adapter.py [23%]
packages/core/tests/test_review.py [25%]
packages/core/tests/test_validation_bank_statement.py [34%]
apps/api/tests/test_backend.py [60%]
eval/tests/test_aligner_e2e.py [88%]
eval/tests/test_geometry_index.py [100%]

=== 63 passed in 1.72s ====
$ 

```