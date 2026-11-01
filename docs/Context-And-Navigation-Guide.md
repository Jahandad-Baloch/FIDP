I would like you to review the Product Requirements Document of Financial Intelligent Document Processing (FIDP) and write the work packages document for Milestone 7. As this is the last milestone, include anything that is remaining or recommended but was not part of the milestone work packages.

The document `Product Requirements Document` was defined before implementation of any of the milestones and there might have changes that and decisions made during the actual implementation of milestones. In that case, prioritize the codebase implementation. The project directory gives a good idea of the implementation.


# Financial Intelligent Document Processing (FIDP)

# Context & Navigation Guide

> **Purpose:** Give AI code-generation systems and human engineers a
> reliable map of the FIDP repository, its architectural boundaries,
> container topology, package ownership, and task-to-module navigation.
> The goal is to keep changes narrow, preserve contracts between layers,
> and avoid unrelated edits.
>
> **Evidence boundary:** This guide is based on the supplied project
> tree, UV workspace dependency listing, NPM dependency listing, Docker
> Compose configuration, and the two Dockerfiles. Where the supplied
> material lists a filename but does not expose its implementation, this
> guide describes only the role suggested by its location/name and marks
> behavior as **verify in source**. Do not treat inferred behavior as an
> implementation guarantee.

------------------------------------------------------------------------

## 1. Repository at a glance

FIDP is organized as a Python UV workspace plus a React/TypeScript web
application:

``` text
/
├── apps/
│   ├── api/                 # Python API and worker application
│   └── web/                 # React + TypeScript browser application
├── packages/
│   ├── contracts/           # Shared Python contracts and document schemas
│   └── core/                # Shared processing, alignment, geometry and review logic
├── eval/                    # Evaluation package and evaluation tests
├── docs/                    # Product, milestone, status and navigation documents
├── data/artifacts/          # Local artifact data directory in the repository tree
├── scripts/                 # Repository utilities
├── docker-compose.yml       # Local multi-container topology
├── pyproject.toml           # Root UV workspace configuration
└── uv.lock                  # Locked Python dependency graph
```

### Architectural orientation

-   **`apps/api`** is the application/integration layer. It contains
    HTTP routers, API startup/dependencies, persistence adapters,
    provider adapters, pipeline orchestration, storage, and the worker
    entry point.
-   **`packages/contracts`** is the shared contract layer. It contains
    document types, pipeline/run/job state contracts, results,
    artifacts, provenance, settings, views, and webhook-related
    contracts.
-   **`packages/core`** is the shared domain/processing layer. It
    contains alignment, geometry, document-specific logic, validation,
    review, pointers, pipeline catalog, result migrations, and webhook
    signing.
-   **`eval`** is a separate evaluation package that depends on
    contracts and core.
-   **`apps/web`** is the browser UI. It contains feature components,
    API/type/schema utilities, stores, and end-to-end tests.
-   **`docker-compose.yml`** defines four services: PostgreSQL, API,
    worker, and web.

Do not collapse these layers merely to make a change appear local. A
change to a shared contract may require coordinated updates in core,
API, web, fixtures, and tests.

------------------------------------------------------------------------

## 2. Hard architectural boundaries

Treat the following as the default dependency direction. Confirm actual
import rules in the root configuration before changing them.

``` text
                 ┌────────────────────┐
                 │      apps/web      │
                 │ React / TypeScript│
                 └─────────┬──────────┘
                           │ HTTP / SSE / JSON
                           ▼
┌───────────────────────────────────────────────────────────┐
│                         apps/api                           │
│ routers · dependencies · pipeline · providers · DB · worker│
└────────────────────────────┬──────────────────────────────┘
                             │
                ┌────────────┴────────────┐
                ▼                         ▼
      ┌───────────────────┐     ┌───────────────────┐
      │ packages/contracts│◄────│  packages/core   │
      │ shared data/API   │     │ domain algorithms│
      │ contracts         │     │ processing logic │
      └───────────────────┘     └───────────────────┘
                ▲                         ▲
                └────────────┬────────────┘
                             │
                       ┌─────┴─────┐
                       │   eval    │
                       │ evaluation│
                       └───────────┘
```

### Boundary rules

1.  **Contracts are shared vocabulary.** If a field, enum, schema,
    result shape, pipeline state, or document-type contract changes,
    inspect the corresponding consumers before editing them.
2.  **Core owns reusable domain behavior.** Prefer implementing reusable
    alignment, geometry, validation, review, or document-processing
    behavior in `packages/core` rather than duplicating it in API routes
    or UI components.
3.  **API owns application wiring and infrastructure adapters.** Keep
    HTTP concerns, dependency construction, persistence, provider
    integration, queue/worker execution, and storage integration in
    `apps/api`.
4.  **Web owns presentation and client interaction.** Do not put
    server-side business rules in React components when they belong in
    contracts or core.
5.  **Eval is a consumer, not the place to redefine production
    contracts.** Evaluation-specific scoring/reporting belongs in
    `eval`; shared domain behavior belongs in core/contracts.
6.  **Avoid reverse dependencies.** `contracts` should not depend on
    `core` or `api`; `core` should not depend on `api`; shared packages
    should not import from `apps/web`.
7.  **Do not create parallel definitions.** Reuse the canonical
    contracts and types rather than adding a second representation of
    the same concept in API or web.
8.  **Preserve persistence boundaries.** Database models/repositories
    are in the API package; do not move SQLAlchemy concerns into
    contracts or core based only on convenience.
9.  **Preserve provider boundaries.** External model/provider
    integration is represented under `apps/api/src/fidp_api/providers`;
    keep provider-specific request/retry behavior behind that adapter
    layer unless source code demonstrates a different established
    pattern.
10. **Make the smallest coherent change.** A cross-package change is
    appropriate only when the contract or behavior genuinely crosses the
    boundary.

> The supplied tree does not include the root `pyproject.toml` contents
> or import-linter configuration. The dependency direction above is the
> intended navigation/ownership rule inferred from the package layout
> and workspace dependency listing; verify the enforced import contracts
> before relying on them as automated rules.

------------------------------------------------------------------------

## 3. Python UV workspace and package ownership

The root UV workspace lists four first-party packages:

  -----------------------------------------------------------------------
  Workspace package       Directory               Direct first-party
                                                  dependencies shown
  ----------------------- ----------------------- -----------------------
  `fidp-contracts`        `packages/contracts`    ---

  `fidp-core`             `packages/core`         `fidp-contracts`

  `fidp-api`              `apps/api`              `fidp-contracts`,
                                                  `fidp-core`

  `fidp-eval`             `eval`                  `fidp-contracts`,
                                                  `fidp-core`
  -----------------------------------------------------------------------

The workspace also lists development tools: `import-linter`, `mypy`,
`pytest`, `pytest-asyncio`, and `ruff`.

### 3.1 `packages/contracts` --- canonical contracts

Path: `packages/contracts/src/fidp_contracts/`

  -----------------------------------------------------------------------
  Module/path                         Navigation purpose suggested by
                                      name
  ----------------------------------- -----------------------------------
  `doctypes/base.py`                  Shared base document-type
                                      definitions

  `doctypes/bank_statement.py`        Bank-statement contract

  `doctypes/invoice.py`               Invoice contract

  `doctypes/export.py`                Document-type export definitions

  `doctypes/registry.py`              Document-type registry

  `alignment.py`                      Alignment-related contract types

  `artifacts.py`                      Artifact contract definitions

  `audit.py`                          Audit contract definitions

  `catalog.py`                        Catalog contract definitions

  `common.py`                         Shared/common contract types

  `documents.py`                      Document contract definitions

  `errors.py`                         Shared error representations

  `evaluation.py`                     Evaluation contract definitions

  `layout.py`                         Layout contract definitions

  `llm.py`                            LLM-related contract definitions

  `pipeline/jobs.py`                  Job contract definitions

  `pipeline/kinds.py`                 Pipeline kind definitions

  `pipeline/runs.py`                  Run contract definitions

  `pipeline/state.py`                 Pipeline state definitions

  `provenance.py`                     Provenance contract definitions

  `results.py`                        Result contract definitions

  `settings.py`                       Settings contract definitions

  `testing.py`                        Shared testing utilities/fixtures
                                      (verify exact contents)

  `views.py`                          View/read-model contract
                                      definitions

  `webhooks.py`                       Webhook contract definitions
  -----------------------------------------------------------------------

**Change here when:** adding/changing a shared schema, DTO, enum,
document type, pipeline state, result shape, artifact representation,
provenance shape, or API-facing contract.

**Before editing:** search all imports/usages in `packages/core`,
`apps/api`, `eval`, and generated/web-facing schemas. Check
`packages/contracts/tests/test_contracts.py` and relevant fixtures.

**Do not put here:** database sessions/models, FastAPI routers, provider
clients, React components, or algorithms that require infrastructure.

### 3.2 `packages/core` --- reusable domain and processing logic

Path: `packages/core/src/fidp_core/`

  Module/path                      Navigation purpose suggested by name
  -------------------------------- --------------------------------------
  `aligner/engine.py`              Alignment engine
  `aligner/forms.py`               Form-related alignment logic
  `aligner/realign.py`             Realignment behavior
  `aligner/rows.py`                Row alignment behavior
  `aligner/scalars.py`             Scalar alignment behavior
  `aligner/view.py`                Alignment view/projection
  `cost.py`                        Cost-related domain logic
  `doctypes/bank_statement.py`     Bank-statement domain behavior
  `doctypes/invoice.py`            Invoice domain behavior
  `doctypes/exports.py`            Document-type export behavior
  `geometry/geometry_index.py`     Geometry indexing
  `geometry/layout_adapter.py`     Layout-to-geometry adaptation
  `pipeline_catalog.py`            Pipeline catalog logic
  `pointers.py`                    Pointer/path utilities
  `result_migrations.py`           Result migration logic
  `review.py`                      Review-related domain behavior
  `validation/bank_statement.py`   Bank-statement validation
  `validation/invoice.py`          Invoice validation
  `webhook_signing.py`             Webhook signing logic

**Change here when:** implementing reusable alignment, geometry,
validation, review, document-specific processing, pointer,
pipeline-catalog, result-migration, or signing behavior that should not
depend on API infrastructure.

**Before editing:** inspect the corresponding contracts module and
tests. Relevant tests visible in the tree include
`test_layout_adapter.py`, `test_review.py`,
`test_validation_bank_statement.py`, and `test_validation_invoice.py`.

**Do not put here:** FastAPI route handlers, SQLAlchemy
repositories/sessions, container configuration, browser UI state, or
provider SDK orchestration.

### 3.3 `apps/api` --- API application, adapters, persistence and worker

Path: `apps/api/src/fidp_api/`

  -----------------------------------------------------------------------
  Module/path                         Navigation purpose suggested by
                                      name
  ----------------------------------- -----------------------------------
  `main.py`                           FastAPI application entry point

  `dependencies.py`                   Application dependency wiring

  `settings.py`                       API/runtime settings

  `security.py`                       API security concerns

  `storage.py`                        Artifact storage adapter

  `worker.py`                         Worker process entry point

  `db/base.py`                        Database base definitions

  `db/mapping.py`                     Database/domain mapping

  `db/models.py`                      Persistence models

  `db/queue.py`                       Database-backed queue support

  `db/session.py`                     Database session setup

  `db/usage.py`                       Usage persistence/support

  `db/repositories/artifacts.py`      Artifact repository

  `db/repositories/documents.py`      Document repository

  `db/repositories/results.py`        Result repository

  `pipeline/audit.py`                 Pipeline audit integration

  `pipeline/context.py`               Pipeline execution context

  `pipeline/nodes.py`                 Pipeline nodes

  `pipeline/runner.py`                Pipeline execution runner

  `providers/base.py`                 Provider abstraction/base

  `providers/fake.py`                 Fake provider implementation

  `providers/openai_compatible.py`    OpenAI-compatible provider adapter

  `providers/retry.py`                Provider retry behavior

  `routers/bootstrap.py`              Bootstrap endpoints

  `routers/documents.py`              Document endpoints

  `routers/events.py`                 Event endpoints

  `routers/results.py`                Result endpoints

  `routers/runs.py`                   Run endpoints

  `routers/settings.py`               Settings endpoints
  -----------------------------------------------------------------------

**Change here when:** changing HTTP routes, API dependency wiring,
database persistence, repositories, provider adapters, application-level
pipeline execution, storage integration, or worker lifecycle.

**Before editing:** trace the relevant router through its dependencies,
repository/provider/storage adapters, and the contracts/core functions
it calls. Inspect the matching API tests.

**Do not put here:** shared schemas that belong in contracts, reusable
algorithms that belong in core, or browser-specific behavior.

### 3.4 `eval` --- evaluation tooling

Path: `eval/src/fidp_eval/`

-   `runner.py`: evaluation execution entry point/runner.
-   `score.py`: scoring logic.
-   `report.py`: report generation.
-   `synthetic/statement.py`: synthetic statement data generation
    (verify exact behavior).
-   `__main__.py`: module CLI entry point.

The workspace listing shows `fidp-eval` depending on `fidp-contracts`
and `fidp-core`, plus `reportlab` and its type package.

**Change here when:** modifying evaluation orchestration, scoring,
reporting, or evaluation-only synthetic data.

**Do not put here:** production pipeline behavior or duplicate
production validation/alignment logic. Reuse core/contracts.

------------------------------------------------------------------------

## 4. Web application navigation

Path: `apps/web/src/`

The NPM dependency listing includes React, TypeScript, Vite, TanStack
Query, Zustand, XYFlow, Monaco, PDF.js, Zod, and Playwright. Use the
existing library already serving the feature; do not introduce a
competing state, graph, editor, PDF, or validation framework without a
clear requirement.

### 4.1 UI feature map

  ------------------------------------------------------------------------------------------------------------
  Feature area            Files                                          Use for
  ----------------------- ---------------------------------------------- -------------------------------------
  Application entry       `App.tsx`, `main.tsx`, `App.css`, `index.css`  App composition, bootstrap and global
                                                                         styling

  Layout                  `components/layout/AppShell.tsx`, `layout.css` Shared application shell/layout

  Queue                   `components/queue/BatchUploadModal.tsx`,       Batch upload and document queue UI
                          `DocumentQueueTable.tsx`, `queue.css`          

  Review                  `components/review/HitlToolbar.tsx`,           Human-in-the-loop review
                          `ReviewQueueSidebar.tsx`, `review.css`         controls/sidebar

  Viewer                  `components/viewer/PdfViewport.tsx`,           PDF viewing, overlays, interaction
                          `HighlightLayer.tsx`, `InteractionLayer.tsx`,  and manual links
                          `ManualLinkDialog.tsx`, `viewer.css`           

  Pipeline                `components/pipeline/PipelineGraphView.tsx`,   Pipeline graph and run metrics
                          `PipelineNodeComponent.tsx`,                   
                          `RunMetricsPanel.tsx`, `pipeline.css`          

  Settings                `components/settings/SettingsPage.tsx`,        Settings and configuration UI
                          `CredentialsManager.tsx`,                      
                          `HitlPolicyForm.tsx`, `ModelSettingsForm.tsx`, 
                          `settings.css`                                 

  Dialogs                 `components/dialogs/ConflictModal.tsx`         Conflict dialog

  Editor                  `components/editor/MonacoJsonEditor.tsx`,      JSON editing
                          `editor.css`                                   

  API/contracts           `lib/api.ts`, `contracts.d.ts`, `schemas.ts`,  API access and client-side
                          `types.ts`                                     contract/type/schema definitions

  Review utilities        `lib/review.ts`, `provenance.ts`,              Review/provenance/pointer/selection
                          `jsonPointerMap.ts`, `rekey.ts`,               utilities
                          `selection.ts`                                 

  Pipeline utilities      `lib/flowGraph.ts`, `usePipelineEvents.ts`     Graph transformation and pipeline
                                                                         event subscription

  Client stores           `lib/stores/draftStore.ts`,                    Draft and selection state
                          `selectionStore.ts`                            
  ------------------------------------------------------------------------------------------------------------

### 4.2 Web change rules

1.  Start with the feature component, then follow its imports into
    `lib/`, stores, and API calls.
2.  Treat `lib/contracts.d.ts`, `lib/types.ts`, and `lib/schemas.ts` as
    related but distinct client-side definitions. Confirm which is
    canonical/generated before changing any of them.
3.  Keep API request/response handling in `lib/api.ts` or the
    established API utility path rather than scattering fetch logic
    across components.
4.  Keep shared draft/selection state in the existing stores when that
    is the established pattern; do not create a second global store for
    the same state.
5.  For pipeline graph changes, inspect both `flowGraph.ts` and the
    graph components. The dependency list shows `@xyflow/react`.
6.  For PDF display/interaction changes, inspect the viewer component
    family together. The dependency list shows `pdfjs-dist`.
7.  For JSON editor changes, stay within the editor component and its
    styles unless a shared data contract is genuinely changing. The
    dependency list shows Monaco packages.
8.  Keep feature-specific CSS beside its feature where the tree already
    does so.
9.  Do not modify Playwright configuration or E2E tests to mask a
    product behavior regression.

### 4.3 Web tests and build configuration

-   E2E specs: `apps/web/e2e/operator-journey.spec.ts`,
    `apps/web/e2e/workspace.spec.ts`.
-   Playwright config: `apps/web/playwright.config.ts`.
-   TypeScript configs: `tsconfig.json`, `tsconfig.app.json`,
    `tsconfig.e2e.json`, `tsconfig.node.json`.
-   Vite config: `vite.config.ts`.
-   Nginx config: `nginx.conf`.

The supplied tree does not include the contents of `package.json`,
`vite.config.ts`, or `nginx.conf`; verify scripts, aliases, proxying,
and SSE behavior in those files before changing build or serving
behavior.

------------------------------------------------------------------------

## 5. Container architecture and runtime topology

`docker-compose.yml` defines four services on one bridge network,
`fidp_internal_network`.

``` text
                         Browser
                            │
                         host :80
                            │
                      ┌─────▼─────┐
                      │ fidp_web  │
                      │ Nginx :80 │
                      └─────┬─────┘
                            │ internal API traffic
                      ┌─────▼─────┐
                      │ fidp_api  │
                      │ Uvicorn   │
                      │ :8000     │
                      └──┬─────┬──┘
                         │     │
            PostgreSQL   │     │ shared artifact volume
                         │     │
                 ┌───────▼┐  ┌─▼────────────┐
                 │fidp_   │  │ artifacts_data│
                 │postgres│  │ /data/artifacts│
                 └────────┘  └──────▲───────┘
                                    │
                              ┌─────┴─────┐
                              │fidp_worker│
                              │Python     │
                              │module     │
                              └───────────┘
```

The diagram is conceptual. The Compose file places all four services on
the same internal bridge network; the worker also depends on PostgreSQL
and API startup.

### 5.1 Service inventory

  ---------------------------------------------------------------------------------------------------------------------------------
  Compose        Container name    Image/build              Main command                                             Host port
  service                                                                                                            
  -------------- ----------------- ------------------------ -------------------------------------------------------- --------------
  `postgres`     `fidp_postgres`   `postgres:17-alpine`     Image default PostgreSQL entrypoint                      `5432:5432`

  `api`          `fidp_api`        `apps/api/Dockerfile`,   `uvicorn fidp_api.main:app --host 0.0.0.0 --port 8000`   `8000:8000`
                                   target `runtime`                                                                  

  `worker`       `fidp_worker`     `apps/api/Dockerfile`,   `python -m fidp_api.worker`                              None
                                   target `runtime`                                                                  

  `web`          `fidp_web`        `apps/web/Dockerfile`    Nginx foreground                                         `80:80`
  ---------------------------------------------------------------------------------------------------------------------------------

### 5.2 PostgreSQL container

-   Image: `postgres:17-alpine`.
-   Container name: `fidp_postgres`.
-   Database defaults: user `fidp`, database `fidp`; password default is
    a development fallback.
-   Host port mapping: `5432:5432`.
-   Persistent volume: named volume `fidp_postgres_data` mounted at
    `/var/lib/postgresql/data`.
-   Health check: `pg_isready` using the configured user/database.
-   Health-check cadence: 5-second interval, 5-second retry count,
    3-second timeout, 10-second start period as declared in Compose.

**Operational boundary:** database files live in the named volume, not
in the API image. Schema changes belong in API Alembic migrations
(`apps/api/migrations`), not in ad hoc container initialization edits
unless the project explicitly adopts that pattern.

**Relevant code:** `apps/api/src/fidp_api/db/`, `apps/api/alembic.ini`,
`apps/api/migrations/`.

### 5.3 API container

-   Built from `apps/api/Dockerfile`, target `runtime`.
-   Container name: `fidp_api`.
-   Runs Uvicorn on `0.0.0.0:8000`.
-   Reads `.env` and overrides/sets the Compose database URL and storage
    directory.
-   Database URL points to the Compose service hostname `postgres` on
    port `5432`; inside the Compose network, use service DNS, not
    `localhost`.
-   `FIDP_STORAGE_DIR=/data/artifacts`.
-   Mounts `artifacts_data` at `/data/artifacts`.
-   Waits for PostgreSQL health before starting.
-   Health check calls `http://localhost:8000/api/health`.
-   Host exposes port `8000`.

**Relevant code:** `main.py`, `dependencies.py`, `settings.py`,
`routers/`, `db/`, `storage.py`, `pipeline/`.

### 5.4 Worker container

-   Uses the same API Dockerfile and `runtime` target as the API.
-   Container name: `fidp_worker`.
-   Runs `python -m fidp_api.worker`.
-   Reads `.env`; uses the same Compose database URL and
    `FIDP_STORAGE_DIR`.
-   Mounts the same `artifacts_data` volume at `/data/artifacts`.
-   Depends on PostgreSQL being healthy and the API service having
    started.
-   Has no host port mapping in the supplied Compose configuration.

**Important distinction:** API and worker are separate
processes/containers, even though they use the same built image. Do not
assume in-memory state is shared between them. Shared coordination must
use an explicitly shared system such as the database/queue or artifact
volume, according to the implementation.

### 5.5 Web container

The web Dockerfile uses a two-stage build:

**Build stage** - Base: `node:22-alpine`. - Working directory: `/app`. -
Copies `package.json` and `package-lock.json`. - Runs `npm ci`. - Copies
the web application source. - Runs `npm run build`.

**Runtime stage** - Base: `nginx:1.27-alpine`. - Copies
`apps/web/nginx.conf` to `/etc/nginx/nginx.conf`. - Copies compiled
`/app/dist` assets from the builder to `/usr/share/nginx/html`. -
Exposes port 80. - Runs Nginx in the foreground.

Compose publishes host port 80 and waits for API health before starting
the web service.

**Important distinction:** the production web container serves the
compiled frontend; it does not run the Vite development server or Node
application server. Frontend source changes require a new image
build/redeployment to appear in this container.

### 5.6 Volumes and network

  ------------------------------------------------------------------------------------------
  Resource          Compose name              Used by           Container path / purpose
  ----------------- ------------------------- ----------------- ----------------------------
  PostgreSQL volume `fidp_postgres_data`      `postgres`        `/var/lib/postgresql/data`

  Artifact volume   `fidp_artifacts_data`     `api`, `worker`   `/data/artifacts`

  Bridge network    `fidp_internal_network`   all services      Service-to-service
                                                                communication
  ------------------------------------------------------------------------------------------

The repository tree also contains `data/artifacts`. The supplied Compose
file mounts a named Docker volume at `/data/artifacts`; it does not show
a bind mount to the repository's `data/artifacts` directory. Do not
assume those locations are the same.

### 5.7 Container dependency and readiness semantics

Compose declares: - API waits for PostgreSQL `service_healthy`. - Worker
waits for PostgreSQL `service_healthy` and API `service_started`. - Web
waits for API `service_healthy`.

`service_started` means the dependency container has started; it is not
equivalent to application readiness. The worker's own startup/retry
behavior must be verified in `worker.py` and queue/database code.

### 5.8 API Dockerfile: build/runtime responsibilities

The API Dockerfile has two stages.

**Builder stage** - Base:
`ghcr.io/astral-sh/uv:0.6.2-python3.13-bookworm-slim`. - Installs build
tools and PostgreSQL development headers (`build-essential`,
`libpq-dev`, `curl`). - Copies root and workspace package manifests plus
`uv.lock`. - Runs a frozen UV sync for `fidp-api`, without installing
the project source and without dev dependencies. - Copies contracts,
core, and API source trees. - Runs a second frozen sync to install
project code.

**Runtime stage** - Base: `python:3.13-slim-bookworm`. - Sets `/app` as
working directory and uses `/app/.venv/bin` on `PATH`. - Sets unbuffered
Python and default artifact directory. - Copies the `uv` binary into the
runtime image. - Installs runtime OS packages `libpq5` and `curl`. -
Creates non-root user/group `fidp` with UID/GID `10001`. - Creates
`/data/artifacts` and assigns ownership. - Copies `/app` from builder
with ownership assigned to `fidp`. - Runs as `USER fidp`. - Exposes port
8000.

**Implications for changes** - If a new Python workspace package is
required at runtime, inspect and update the Dockerfile's manifest-copy
and source-copy steps as well as the root workspace configuration. - If
a new native dependency is needed, determine whether it is a build-stage
dependency, runtime shared library, or both. - Keep runtime execution
non-root unless there is an explicit, reviewed reason to change it. -
Keep the API and worker compatible with the same runtime image because
Compose builds both from this Dockerfile target. - Preserve frozen
lockfile installation in container builds; do not casually remove
`--frozen`.

### 5.9 Web Dockerfile: build/runtime responsibilities

-   The builder uses Node 22 Alpine and installs locked dependencies
    with `npm ci`.
-   `npm run build` produces `dist`.
-   The runtime uses Nginx 1.27 Alpine and serves static assets.
-   Nginx configuration is copied from the repository and is therefore
    part of runtime behavior, including the supplied comment indicating
    SSE optimizations.

When changing frontend build dependencies, update the appropriate
package manifest and lockfile together. When changing serving, routing,
compression, caching, or SSE behavior, inspect `apps/web/nginx.conf` and
test the built container rather than relying only on Vite development
behavior.

------------------------------------------------------------------------

## 6. Task-to-module navigation matrix

Use this table to choose the smallest initial context set. Expand only
when imports, contracts, or tests demonstrate a dependency.

  ------------------------------------------------------------------------------------------------------------------------------------------------
  Task                   Start here                                            Then inspect                  Likely tests
  ---------------------- ----------------------------------------------------- ----------------------------- -------------------------------------
  Add/change invoice     `packages/contracts/.../doctypes/invoice.py`          core invoice, API             contracts, core invoice validation,
  fields or schema                                                             serialization/routes, web     API tests
                                                                               schemas/types                 

  Add/change             `packages/contracts/.../doctypes/bank_statement.py`   core bank statement, API      contracts, core bank validation, API
  bank-statement fields                                                        serialization/routes, web     tests
  or schema                                                                    schemas/types                 

  Change alignment       `packages/core/.../aligner/`                          contracts `alignment.py`,     `packages/core/tests`, `eval/tests`,
  behavior                                                                     geometry/layout inputs, API   API pipeline tests
                                                                               pipeline integration          

  Change PDF/layout      `packages/core/.../geometry/`                         contracts `layout.py`, viewer `test_layout_adapter.py`, relevant
  geometry mapping                                                             provenance/highlight mapping  web E2E

  Change validation      `packages/core/.../validation/`                       matching contracts document   matching validation tests
  rules                                                                        type and core doctype module  

  Change human review    `packages/core/.../review.py`                         contracts                     `test_review.py`, web E2E
  behavior                                                                     provenance/results/views; web 
                                                                               `lib/review.ts`,              
                                                                               viewer/review components      

  Change result          contracts `results.py`                                core `result_migrations.py`,  contracts, API repository/backend,
  format/migration                                                             API result repository/router, E2E
                                                                               web result consumers          

  Change                 contracts `pipeline/`                                 API `pipeline/`,              contracts, API pipeline tests, web
  pipeline/run/job state                                                       routers/runs, web             E2E
                                                                               graph/events/types            

  Change provider/model  API `providers/`                                      API settings, pipeline        `test_providers.py`, pipeline tests
  integration                                                                  nodes/runner, contracts       
                                                                               `llm.py`/settings             

  Change queue           API `db/queue.py`, worker                             routers/documents/runs,       `test_queue_resilience.py`,
  behavior/reliability                                                         pipeline runner, Compose      backend/E2E
                                                                               worker                        

  Change                 API `db/models.py`, repositories, migrations          mapping/session, contracts,   `test_storage_and_repositories.py`,
  persistence/schema                                                           storage callers               backend tests

  Change artifact        API `storage.py`, artifact repository                 Compose volume and runtime    storage/repository tests
  storage                                                                      settings                      

  Add/change HTTP        API `routers/<area>.py`                               dependencies, contracts,      API backend tests, web E2E
  endpoint                                                                     repositories/services,        
                                                                               `lib/api.ts`                  

  Change API events/SSE  API `routers/events.py`                               `lib/usePipelineEvents.ts`,   API tests, web E2E, container test
                                                                               Nginx config, event contracts 

  Change queue UI        web `components/queue/`                               `lib/api.ts`, types/schemas,  `workspace.spec.ts`,
                                                                               draft/selection stores        `operator-journey.spec.ts`

  Change PDF viewer      web `components/viewer/`                              `lib/provenance.ts`,          operator journey E2E
  interaction                                                                  `jsonPointerMap.ts`,          
                                                                               `selection.ts`, `review.ts`   

  Change pipeline graph  web `components/pipeline/`                            `lib/flowGraph.ts`,           workspace/operator E2E
  visualization                                                                `usePipelineEvents.ts`,       
                                                                               contracts/types               

  Change settings UI     web `components/settings/`                            API settings router,          backend tests and E2E
                                                                               contracts settings,           
                                                                               `lib/api.ts`                  

  Change evaluation      `eval/src/fidp_eval/score.py`, `report.py`            contracts evaluation and core `eval/tests/`
  scoring/report                                                               behavior                      

  Change container       `docker-compose.yml`, relevant Dockerfile             settings, health endpoint,    image build and Compose smoke test
  startup/build                                                                Nginx config, workspace       
                                                                               manifests                     

  Change database schema `apps/api/migrations/versions/`                       models, mapping,              migration upgrade test and repository
                                                                               repositories, contracts if    tests
                                                                               serialized shape changes      
  ------------------------------------------------------------------------------------------------------------------------------------------------

------------------------------------------------------------------------

## 7. Naming and placement conventions

The supplied tree establishes these conventions; follow them unless
existing source code demonstrates a more specific rule.

### Python

-   Import packages from their source package names: `fidp_api`,
    `fidp_contracts`, `fidp_core`, and `fidp_eval`.
-   Keep API application code under `apps/api/src/fidp_api/`.
-   Keep reusable shared code under the corresponding
    `packages/*/src/<package_name>/`.
-   Use the existing domain subpackages (`doctypes`, `pipeline`,
    `validation`, `geometry`, `aligner`) rather than creating a new
    top-level module for an existing domain.
-   Keep tests under each package/application's `tests/` directory.
-   Migration revisions belong under `apps/api/migrations/versions/`.
-   Preserve the existing snake_case Python module naming.

### TypeScript/React

-   Use `.tsx` for React components and `.ts` for non-component
    utilities, as shown by the existing tree.
-   Component files use PascalCase names (for example,
    `PdfViewport.tsx`, `SettingsPage.tsx`).
-   Utility modules use camelCase names (for example, `flowGraph.ts`,
    `jsonPointerMap.ts`, `usePipelineEvents.ts`).
-   Keep feature components and their styles in the corresponding
    feature directory.
-   Preserve the established `lib/` separation for API, types, schemas,
    stores, and cross-component utilities.

### Tests

-   Python test modules use the `test_*.py` pattern.
-   Web E2E specs use `.spec.ts`.
-   Add tests beside the package/application whose behavior they verify.
-   Prefer extending the nearest relevant test suite over creating a
    broad, unrelated test module.

### Generated and fixture data

-   `packages/contracts/fixtures/` contains public and private sample
    document fixtures, plus a `generated/` directory.
-   `packages/core/tests/fixtures/` contains synthetic geometry/layout
    fixtures and a synthetic statement PDF.
-   `scripts/export_json_schema.py` is a schema-export utility.
-   Treat generated outputs and private fixtures as
    sensitive/high-impact. Do not overwrite or expose fixture documents
    without a task-specific reason.

------------------------------------------------------------------------

## 8. Test selection and verification

Run the narrowest useful tests first, then broaden based on the change
surface.

### Backend and shared Python packages

Visible suites: - `apps/api/tests/test_backend.py` -
`apps/api/tests/test_m3_e2e.py` - `apps/api/tests/test_pipeline.py` -
`apps/api/tests/test_providers.py` -
`apps/api/tests/test_queue_resilience.py` -
`apps/api/tests/test_storage_and_repositories.py` -
`packages/contracts/tests/test_contracts.py` -
`packages/core/tests/test_layout_adapter.py` -
`packages/core/tests/test_review.py` -
`packages/core/tests/test_validation_bank_statement.py` -
`packages/core/tests/test_validation_invoice.py` -
`eval/tests/test_aligner_e2e.py` - `eval/tests/test_geometry_index.py`

Use the repository's configured UV commands; inspect root/package
`pyproject.toml` files for exact scripts and pytest configuration. The
supplied material does not include those command definitions, so do not
assume a particular task alias exists.

### Web

Visible E2E suites: - `apps/web/e2e/operator-journey.spec.ts` -
`apps/web/e2e/workspace.spec.ts`

Use scripts defined in `apps/web/package.json`; its contents were not
supplied. The dependency list confirms Playwright is installed, but does
not establish exact script names.

### Container verification

For changes to Compose, Dockerfiles, migrations, Nginx, environment
variables, health checks, or service startup: 1. Build the affected
image(s). 2. Start the relevant Compose services. 3. Confirm health
checks and service readiness. 4. Exercise the affected API/UI path. 5.
Verify shared artifact persistence and worker behavior when applicable.
6. Inspect logs for startup, connection, migration, and SSE errors.

Do not claim a container-level test passed unless it was actually run.

------------------------------------------------------------------------

## 9. AI coding-agent operating protocol

Before editing:

1.  **Classify the task.** Identify whether it is a contract,
    core-domain, API/infrastructure, web, evaluation, or container task.
2.  **Choose the owning module.** Use the navigation matrix; do not
    begin by loading the whole repository.
3.  **Read the narrow context.** Inspect the target file, its direct
    imports/callers, the matching contract, and the closest tests.
4.  **Identify the change boundary.** List the files expected to change
    and why each is in scope.
5.  **Check for generated files.** Determine whether schemas, lockfiles,
    generated types, or artifacts are generated and identify their
    source of truth before editing.
6.  **Preserve public shapes.** Treat shared contracts, API responses,
    persisted result formats, and web-consumed event payloads as
    compatibility surfaces.
7.  **Make a minimal patch.** Do not reformat, rename, or refactor
    unrelated modules.
8.  **Test proportionally.** Run targeted tests first; broaden only when
    the dependency surface requires it.
9.  **Review the diff.** Confirm every changed file is justified by the
    task.
10. **Report boundaries and verification.** State changed modules, tests
    run, tests not run, and any compatibility or migration concerns.

### Mandatory scope discipline

-   Do not modify unrelated docs, fixtures, lockfiles, migrations, or UI
    features.
-   Do not change a shared contract without searching its consumers.
-   Do not change a database model without checking mapping, repository,
    migration, and API serialization effects.
-   Do not change a route without checking its request/response
    contracts and web caller.
-   Do not change a pipeline node without checking pipeline
    state/run/job contracts and worker execution.
-   Do not change event payloads without checking both the API event
    producer and web event consumer.
-   Do not modify Docker Compose or Dockerfiles for a code-only task
    unless the code change introduces a real runtime/build requirement.
-   Do not add dependencies if an installed dependency already solves
    the problem.
-   Do not move code across package boundaries merely to reduce the
    number of files touched.
-   Do not infer undocumented behavior from filenames; inspect
    implementation and tests.

### Suggested task plan template

``` text
Task:
Owning layer:
Initial files to inspect:
Related contracts:
Callers/consumers:
Tests to run:
Expected files in scope:
Out-of-scope files:
Compatibility/migration considerations:
```

### Suggested completion report template

``` text
Implemented:
- ...

Files changed and reason:
- ...

Tests/verification:
- Passed:
- Not run:

Boundary review:
- Confirmed consumers:
- Compatibility/migration notes:
- Known gaps:
```

------------------------------------------------------------------------

## 10. Sensitive and high-impact areas

Treat these areas as requiring extra care:

-   **Private fixtures:** `packages/contracts/fixtures/private/`
    contains bank-statement and invoice PDFs. Do not copy their contents
    into logs, docs, prompts, test snapshots, or public fixtures.
-   **Credentials:** settings and credential-management code are
    security-sensitive. Avoid logging secrets or returning them in API
    responses.
-   **Database migrations:** migration history is persistent state. Do
    not rewrite an already-applied migration; add a new revision when
    required by the project's migration policy.
-   **Artifacts:** API and worker share the artifact volume. Avoid
    changing storage paths or cleanup behavior without considering both
    processes.
-   **Pipeline state/results:** these are likely consumed by API, UI,
    persistence, and evaluation. Confirm compatibility across all
    consumers.
-   **Provenance and review pointers:** changes can affect the
    connection between extracted values and source-document regions.
    Test both backend/domain mapping and UI highlighting/interaction.
-   **Webhook signing:** preserve security properties and avoid
    weakening verification to simplify tests.
-   **Container identity:** the API runtime runs as a non-root `fidp`
    user. Preserve file ownership and writable-directory requirements.

------------------------------------------------------------------------

## 11. Known information gaps to verify in source

The supplied repository snapshot provides the directory tree and
selected configuration/dependency listings, but not the implementation
contents of most files. Before making implementation-level claims or
changing behavior, inspect:

-   Root and package `pyproject.toml` files for workspace membership,
    dependency groups, import-linter contracts, test/lint/type-check
    commands, and package metadata.
-   `apps/api/pyproject.toml` and `uv.lock` for exact dependency
    versions and optional groups.
-   `apps/web/package.json` and lockfile for exact scripts and versions.
-   `apps/web/nginx.conf` for actual proxy routes, buffering/timeouts,
    static fallback, and SSE configuration.
-   API settings and `.env` handling for required variables and
    defaults.
-   API router implementations for exact endpoint paths and response
    models.
-   `worker.py`, queue code, and pipeline runner for scheduling, retry,
    concurrency, and shutdown semantics.
-   `db/models.py`, repositories, and Alembic migrations for actual
    persistence schema.
-   `storage.py` for artifact naming, path safety, retention, and
    filesystem behavior.
-   `contracts.d.ts` and schema export workflow for the source of truth
    and generation process.
-   Existing docs under `docs/` for milestone decisions and intended
    product behavior.

If these files disagree with this guide's inferred module descriptions,
the implementation and explicit architectural tests are authoritative.
Update this guide only when the repository's architecture actually
changes.

------------------------------------------------------------------------

## 12. Quick reference

-   **Shared schema/DTO/enum:** `packages/contracts`
-   **Reusable processing/domain algorithm:** `packages/core`
-   **HTTP endpoint/application wiring:**
    `apps/api/src/fidp_api/routers` and `dependencies.py`
-   **Database model/repository/migration:** `apps/api/src/fidp_api/db`
    and `apps/api/migrations`
-   **Provider integration:** `apps/api/src/fidp_api/providers`
-   **Pipeline execution/worker:** `apps/api/src/fidp_api/pipeline` and
    `worker.py`
-   **Artifact storage:** `apps/api/src/fidp_api/storage.py` plus
    Compose artifact volume
-   **React feature UI:** `apps/web/src/components/<feature>`
-   **Web API/types/schemas/stores:** `apps/web/src/lib`
-   **Evaluation:** `eval/src/fidp_eval`
-   **Python container build:** `apps/api/Dockerfile`
-   **Web container build/serve:** `apps/web/Dockerfile` and
    `apps/web/nginx.conf`
-   **Local service topology:** root `docker-compose.yml`
-   **Python workspace lock/config:** root `pyproject.toml` and
    `uv.lock`

**Default rule:** inspect the owner module, its shared contract, its
direct consumers, and its nearest tests. Change nothing else unless the
dependency graph proves it is necessary.
