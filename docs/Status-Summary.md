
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

## Verification and Push
```bash
baloch@Baloch:~/projects/idp/fidp$  source /home/baloch/projects/idp/fidp/.venv/bin/activate
(fidp-workspace) baloch@Baloch:~/projects/idp/fidp$ uv lock
Resolved 95 packages in 2ms
(fidp-workspace) baloch@Baloch:~/projects/idp/fidp$ uv sync --all-packages
Resolved 95 packages in 2ms
Checked 91 packages in 0.88ms
(fidp-workspace) baloch@Baloch:~/projects/idp/fidp$ uv run python -c "import fidp_contracts, fidp_core, fidp_api, fidp_eval; print('ok')"
ok
(fidp-workspace) baloch@Baloch:~/projects/idp/fidp$ uv run python scripts/export_json_schema.py build/contracts.schema.json
wire :  173 definitions -> build/contracts.schema.json
all  :  201 definitions (16 tables) -> build/all-models.schema.json
note: skipped fidp_contracts.common.Paged: unbound generic (see generic_instances)
note: skipped fidp_contracts.llm.LlmExtractionEnvelope: unbound generic (see generic_instances)
note: skipped fidp_contracts.pipeline.jobs.Job: unbound generic (see generic_instances)
note: skipped fidp_contracts.results.ExtractionResult: unbound generic (see generic_instances)
note: skipped fidp_api.settings.AppSettings: BaseSettings (env config)
(fidp-workspace) baloch@Baloch:~/projects/idp/fidp$ npx json-schema-to-typescript -i build/contracts.schema.json \
-o apps/web/src/lib/contracts.d.ts --unreachableDefinitions
npm notice run npx
npm notice run 'json2ts' -i build/contracts.schema.json -o apps/web/src/lib/contracts.d.ts --unreachableDefinitions
(fidp-workspace) baloch@Baloch:~/projects/idp/fidp$ uv run ruff check --fix . && uv run ruff format .
All checks passed!
114 files left unchanged
(fidp-workspace) baloch@Baloch:~/projects/idp/fidp$ uv run lint-imports

Contracts

Analyzed 121 files, 435 dependencies.

Layering: api/eval -> core -> contracts KEPT
Contracts stay pure KEPT

Contracts: 2 kept, 0 broken.
(fidp-workspace) baloch@Baloch:~/projects/idp/fidp$ uv run mypy . --exclude-gitignore
Success: no issues found in 106 source files
(fidp-workspace) baloch@Baloch:~/projects/idp/fidp$ docker compose up -d postgres
[+] up 1/1
 ✔ Container fidp_postgres Running                                                                             0.0s
(fidp-workspace) baloch@Baloch:~/projects/idp/fidp$ uv run pytest
 test session starts 
platform linux -- Python 3.13.15, pytest-9.1.1, pluggy-1.7.0
rootdir: /home/baloch/projects/idp/fidp
configfile: pyproject.toml
testpaths: packages/contracts/tests, packages/core/tests, apps/api/tests, eval/tests
plugins: asyncio-1.4.0, anyio-4.15.1, langsmith-0.14.11
asyncio: mode=Mode.STRICT, debug=False, asyncio_default_fixture_loop_scope=None, asyncio_default_test_loop_scope=function
collected 86 items                                                                                                

packages/contracts/tests/test_contracts.py ...........[ 16%]
packages/core/tests/test_layout_adapter.py .          [ 17%]
packages/core/tests/test_review.py .                  [ 18%]
packages/core/tests/test_validation_bank_statement.py [ 25%]
packages/core/tests/test_validation_invoice.py ...    [ 29%]
apps/api/tests/test_backend.py .....................  [ 53%]
apps/api/tests/test_m3_e2e.py .                       [ 54%]
apps/api/tests/test_pipeline.py .                     [ 55%]
apps/api/tests/test_providers.py ....                 [ 60%]
apps/api/tests/test_queue_resilience.py ...           [ 63%]
apps/api/tests/test_storage_and_repositories.py ....  [ 68%]
eval/tests/test_aligner_e2e.py ..................     [ 89%]
eval/tests/test_geometry_index.py .........           [100%]

86 passed in 2.32sgit add .
(fidp-workspace) baloch@Baloch:~/projects/idp/fidp$ git add .
(fidp-workspace) baloch@Baloch:~/projects/idp/fidp$ git commit -m "Passes Milestone 3 End-to-End Test"
[feature/containers 602b810] Passes Milestone 3 End-to-End Test
 10 files changed, 94 insertions(+), 12890 deletions(-)
(fidp-workspace) baloch@Baloch:~/projects/idp/fidp$ git push -u origin feature/containers
Enumerating objects: 33, done.
Counting objects: 100% (33/33), done.
Delta compression using up to 12 threads
Compressing objects: 100% (15/15), done.
Writing objects: 100% (17/17), 1.78 KiB | 1.78 MiB/s, done.
Total 17 (delta 11), reused 0 (delta 0), pack-reused 0 (from 0)
remote: Resolving deltas: 100% (11/11), completed with 11 local objects.
To https://github.com/Jahandad-Baloch/FIDP.git
   3e35968..602b810  feature/containers -> feature/containers
branch 'feature/containers' set up to track 'origin/feature/containers'.
```

## Project Directory Tree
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
│   ├── Context-And-Navigation-Guide.md
│   ├── Directory-Tree.md
│   ├── PRD-FIDP.md
│   ├── Progress-And-Development-Status_M3.md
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
│   │       └── statement.py
│   └── tests
│       ├── test_aligner_e2e.py
│       └── test_geometry_index.py
├── packages
│   ├── contracts
│   │   ├── fixtures
│   │   │   ├── private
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

55 directories, 172 files

```