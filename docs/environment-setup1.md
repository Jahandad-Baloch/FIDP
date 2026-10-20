## 1. Added TOML configuration files to map Python package directory to the wheel.

### File: eval/pyproject.toml
```
[project]
name = "fidp-eval"
version = "0.1.0"
description = "Evaluation harness and synthetic dataset benchmarks"
requires-python = ">=3.12"
dependencies = [
    "fidp-contracts",
    "pytest>=8.2.0",
]

[tool.uv.sources]
fidp-contracts = { workspace = true }

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

```

## File: apps/api/pyproject.toml
```
[project]
name = "fidp-api"
version = "0.1.0"
description = "FIDP FastAPI Backend and Processing Pipeline"
requires-python = ">=3.12"
dependencies = [
    "fidp-contracts",
    "fastapi>=0.111.0",
    "uvicorn[standard]>=0.30.0",
    "pydantic>=2.7.0",
    "sqlalchemy>=2.0.30",
    "psycopg[binary]>=3.1.18",
    "cryptography>=42.0.0",
    "rapidfuzz>=3.9.0",
    "pdfplumber>=0.11.0",
    "langgraph>=0.1.0",
    "openai>=1.30.0",
    "anthropic>=0.28.0",
]

[tool.uv.sources]
fidp-contracts = { workspace = true }

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"
```

### File: packages/contracts/pyproject.toml
```

[project]
name = "fidp-contracts"
version = "0.1.0"
description = "Pure Pydantic wire contracts and schemas for FIDP"
requires-python = ">=3.12"
dependencies = [
    "pydantic>=2.7.0",
]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/fidp_contracts"]

```

### File: pyproject.toml
```
[project]
name = "fidp-workspace"
version = "0.1.0"
description = "Financial Intelligent Document Processing Monorepo"
requires-python = ">=3.12"
dependencies = [
    "fidp-contracts",
    "fidp-api",
    "fidp-eval",
]

[tool.uv]
package = false

[tool.uv.workspace]
members = [
    "packages/contracts",
    "apps/api",
    "eval",
]

[tool.uv.sources]
fidp-contracts = { workspace = true }
fidp-api = { workspace = true }
fidp-eval = { workspace = true }

[dependency-groups]
dev = [
    "pytest>=8.2.0",
    "pytest-asyncio>=0.23.0",
    "ruff>=0.4.0",
    "mypy>=1.10.0",
]

[tool.ruff]
line-length = 100
target-version = "py312"

[tool.ruff.lint]
select = ["E", "F", "I", "UP", "B", "SIM"]
```

2. Added __init__.py files to the package directory
3. Synced the workspace with uv lock and uv sync
4. Verified the editable import with uv run python -c "import fidp_contracts; print(fidp_contracts.__file__)"￼/home/baloch/projects/idp/fidp/packages/contracts/src/fidp_contracts/__init__.py 
5. Verified the libraries pydantic, fastapi and langgraph are installed in the environment

Here's how the directory looks now.

```text
.venv
.vscode
.vscode/settings.json
apps
apps/api
apps/api/app
apps/api/app/adapters
apps/api/app/adapters/__init__.py
apps/api/app/adapters/layout_adapter.py
apps/api/app/aligner
apps/api/app/aligner/__init__.py
apps/api/app/aligner/alignment.py
apps/api/app/aligner/engine.py
apps/api/app/aligner/realign.py
apps/api/app/aligner/rows.py
apps/api/app/aligner/scalars.py
apps/api/app/aligner/test_aligner.py
apps/api/app/db
apps/api/app/db/__init__.py
apps/api/app/db/models.py
apps/api/app/db/queue.py
apps/api/app/__init__.py
apps/api/src/fidp_api
apps/api/src/fidp_api/__init__.py
apps/api/pyproject.toml
apps/web
apps/web/flowGraph.ts
apps/web/provenance.ts
apps/web/rekey.ts
apps/web/review.ts
apps/web/schemas.ts
apps/web/selection.ts
apps/web/types.ts
docs
docs/data-models.md
docs/environment-setup.md
eval
eval/src/fidp_eval
eval/src/fidp_eval/__init__.py
eval/pyproject.toml
fixtures
packages
packages/contracts
packages/contracts/src
packages/contracts/src/fidp_contracts
packages/contracts/src/fidp_contracts/__pycache__
packages/contracts/src/fidp_contracts/doctypes
packages/contracts/src/fidp_contracts/doctypes/__init__.py
packages/contracts/src/fidp_contracts/doctypes/bank_statement.py
packages/contracts/src/fidp_contracts/doctypes/base.py
packages/contracts/src/fidp_contracts/doctypes/invoice.py
packages/contracts/src/fidp_contracts/pipeline
packages/contracts/src/fidp_contracts/pipeline/errors.py
packages/contracts/src/fidp_contracts/pipeline/jobs.py
packages/contracts/src/fidp_contracts/pipeline/pipeline_state.py
packages/contracts/src/fidp_contracts/pipeline/test_backend.py
packages/contracts/src/fidp_contracts/__init__.py
packages/contracts/src/fidp_contracts/alignment.py
packages/contracts/src/fidp_contracts/artifacts.py
packages/contracts/src/fidp_contracts/audit.py
packages/contracts/src/fidp_contracts/catalog.py
packages/contracts/src/fidp_contracts/common.py
packages/contracts/src/fidp_contracts/contracts.d.ts
packages/contracts/src/fidp_contracts/documents.py
packages/contracts/src/fidp_contracts/errors.py
packages/contracts/src/fidp_contracts/eval.py
packages/contracts/src/fidp_contracts/evaluation.py
packages/contracts/src/fidp_contracts/export.py
packages/contracts/src/fidp_contracts/layout.py
packages/contracts/src/fidp_contracts/llm.py
packages/contracts/src/fidp_contracts/provenance.py
packages/contracts/src/fidp_contracts/results.py
packages/contracts/src/fidp_contracts/review.py
packages/contracts/src/fidp_contracts/score.py
packages/contracts/src/fidp_contracts/settings.py
packages/contracts/src/fidp_contracts/test_contracts.py
packages/contracts/src/fidp_contracts/views.py
packages/contracts/src/fidp_contracts/webhooks.py
packages/contracts/pyproject.toml
.gitignore
.python-version
pyproject.toml
README.md
uv.lock
```

Here's how uv prints the dependency tree at depth 2

```bash
uv tree -d 2
Resolved 81 packages in 9ms
fidp-workspace v0.1.0
├── fidp-api v0.1.0
│   ├── anthropic v1.15.0
│   ├── cryptography v50.0.2
│   ├── fastapi v0.143.3
│   ├── fidp-contracts v0.1.0
│   ├── langgraph v1.2.16
│   ├── openai v3.33.0
│   ├── pdfplumber v0.11.10
│   ├── psycopg[binary] v3.3.6
│   ├── pydantic v2.14.1
│   ├── rapidfuzz v3.14.6
│   ├── sqlalchemy v2.1.5
│   └── uvicorn[standard] v0.54.0
├── fidp-contracts v0.1.0
│   └── pydantic v2.14.1
├── fidp-eval v0.1.0
│   ├── fidp-contracts v0.1.0 (*)
│   └── pytest v9.1.1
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
fidp-contracts v0.1.0 (*)
fidp-api v0.1.0 (*)
(*) Package tree already displayed
```