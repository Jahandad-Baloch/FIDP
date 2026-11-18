# FIDP Local Development & Deployment Guide

## 1. Environment Configuration (`FIDP_` Settings)

`AppSettings` (`apps/api/src/fidp_api/settings.py`) reads environment variables prefixed with `FIDP_` (or a `.env` file in the repo root).

| Variable | Default | Notes |
| --- | --- | --- |
| `FIDP_DATABASE_URL` | `postgresql+psycopg://fidp:fidp_secure_dev_password@postgres:5432/fidp` | Auto-rewrites `@postgres` to `@localhost` when running on host outside Docker. |
| `FIDP_STORAGE_DIR` | `./data/artifacts` (`/data/artifacts` in Docker) | Content-addressed PDF, layout, evidence, batch, and export storage. |
| `FIDP_AUTH_MODE` | `local` | Set to `token` for multi-user enforced login & RBAC. |
| `FIDP_JWT_SECRET` | `None` | **Required & non-default** when `FIDP_AUTH_MODE=token`. |
| `FIDP_JWT_TTL_S` | `3600` | JWT & `fidp_session` cookie TTL in seconds (min `60`). |
| `FIDP_MASTER_KEY` | `None` | **Required & non-default** 32-byte URL-safe base64 Fernet key when `FIDP_AUTH_MODE=token`. Generate via `python -c "from fidp_api.security import generate_master_key; print(generate_master_key())"`. |
| `FIDP_SEED_ADMIN_PASSWORD` | `fidp-dev-admin` | Initial password hashed for `usr_admin_default` by `fidp_api.db.seed`. |
| `FIDP_CORS_ORIGINS` | `["http://localhost:5173","http://localhost:80","http://localhost"]` | JSON array or comma-separated origins. |
| `FIDP_WORKER_POLL_INTERVAL_S` | `1.0` | Queue poll interval when idle. |
| `FIDP_WORKER_HEARTBEAT_INTERVAL_S` | `15.0` | Job lease heartbeat interval (lease duration is `2x`). |
| `FIDP_OTEL_ENDPOINT` | `None` | OTLP gRPC collector URL (e.g., `http://localhost:4317`). Unset = disabled (air-gap safe). |
| `FIDP_OTEL_SERVICE_NAME` | `fidp-api` | Service name reported by API OTel tracer (worker uses `fidp-worker`). |
| `FIDP_ENABLE_LANGSMITH` | `false` | Must remain `false` in production/air-gapped environments. |
| `FIDP_USE_FAKE_LLM` | *(unset)* | Set to `true` in worker environment for deterministic, zero-network local runs. |

---

## 2. Local Development Workflow

### 2.1 Initial Setup
```bash
# 1. Start PostgreSQL 17
docker compose up -d postgres

# 2. Install all workspace Python packages & dev tools
uv sync --all-packages --dev

# 3. Install frontend dependencies
cd apps/web && npm ci && cd ..
```

### 2.2 Database Initialization, Seeding & Clean Reset
Schema creation runs automatically in `main.py` (`lifespan`) and in `fidp_api.db.seed`.

To initialize and seed demo fixtures:
```bash
uv run python -m fidp_api.db.seed
```

If you modify SQLAlchemy models in local development and want a clean database reset:
```bash
docker compose down -v
rm -rf data/artifacts/*
docker compose up -d postgres
uv run python -m fidp_api.db.seed
```

### 2.3 Running Services Locally
Run the API, Worker, and Frontend dev server in separate terminals:

```bash
# Terminal 1: FastAPI API (http://localhost:8000)
uv run uvicorn fidp_api.main:app --host 0.0.0.0 --port 8000 --reload

# Terminal 2: Background Worker
uv run python -m fidp_api.worker
# Or without external LLM API keys:
# FIDP_USE_FAKE_LLM=true uv run python -m fidp_api.worker

# Terminal 3: Vite Frontend (http://localhost:5173, proxies /api -> localhost:8000)
cd apps/web && npm run dev
```

*(You can also launch the backend pair via `scripts/dev_backend.sh`.)*

### 2.4 Contract & Schema Generation Workflow (ADR-001)
Never edit `apps/web/src/lib/contracts.d.ts` by hand. Whenever any model in `packages/contracts` changes:

```bash
uv run python scripts/export_json_schema.py build/contracts.schema.json
npx json-schema-to-typescript -i build/contracts.schema.json -o apps/web/src/lib/contracts.d.ts --unreachableDefinitions
uv run python scripts/export_json_schema.py --check
```

---

## 3. Running with Token Auth & Multi-User Mode

1. Generate strong secrets:
   ```bash
   export FIDP_AUTH_MODE=token
   export FIDP_MASTER_KEY=$(uv run python -c "from fidp_api.security import generate_master_key; print(generate_master_key())")
   export FIDP_JWT_SECRET=$(uv run python -c "import secrets; print(secrets.token_urlsafe(32))")
   export FIDP_SEED_ADMIN_PASSWORD="change-me-local-admin"
   ```
2. Seed the initial admin (`operator@fidp.internal`) and start `api` + `worker` + `web`.
3. Sign in at `http://localhost:5173` (the app detects `401` on `/api/v1/bootstrap` and renders `LoginPage`).
4. As an `admin`, open **Settings → Users & Roles** to create `reviewer` or `viewer` accounts and assign optional `org_id` team scopes.

---

## 4. Docker Compose Deployment

`docker-compose.yml` defines five services on `fidp_internal`:
- **`init-storage`**: Ensures `./data/artifacts` is owned by non-root UID/GID `10001:10001`.
- **`postgres`**: `postgres:17-alpine` with persistent volume `fidp_postgres_data` and `pg_isready` healthcheck.
- **`api`**: Multi-stage Python 3.13 slim image running `uvicorn fidp_api.main:app` on port `8000` (healthcheck on `GET /api/health`).
- **`worker`**: Same API runtime image executing `python -m fidp_api.worker` (starts after `api` is healthy).
- **`web`**: Multi-stage Node 22 build served by `nginx:1.27-alpine` on port `80` with SSE-friendly proxy buffering disabled (`nginx.conf`).

### Build & Launch Full Stack
```bash
# Configure .env with strong FIDP_AUTH_MODE=token secrets for shared/production hosts
docker compose up -d --build

# Seed demo/initial admin user (first run only)
docker compose exec api python -m fidp_api.db.seed

# Tail worker & API logs
docker compose logs -f api worker
```

### Health & Worker Monitoring
- **Liveness:** `GET /api/health/live` → `{"status": "ok"}`
- **Readiness / Status:** `GET /api/health` → returns `database`, `queue_depth`, and `worker_heartbeat_age_s`. If `worker_heartbeat_age_s` is `null` or exceeds `30s`, inspect `docker compose logs worker`.

---

## 5. Quality Gates, Testing & Troubleshooting

### Full CI Parity Check
```bash
# Backend formatting, linting, strict typing, import layering & unit/integration tests
uv run ruff format --check . && uv run ruff check .
uv run mypy --strict packages/contracts packages/core apps/api eval
uv run lint-imports
uv run pytest

# Contract drift check
uv run python scripts/export_json_schema.py --check

# Frontend lint, typecheck & build
cd apps/web && npm run lint && npx tsc --noEmit && npm run build

# Playwright E2E tests (run from apps/web)
cd apps/web && npx playwright test
```

### License Compliance (NFR-SEC-7)
Zero AGPL dependencies are permitted (e.g., PyMuPDF/`fitz` is explicitly forbidden). Run:
```bash
uv run python scripts/check_licenses.py
```

### Troubleshooting Common Issues
- **Worker stuck or `Ctrl+C` ignored while blocked:**
  - Press `Ctrl+C` a second time (the updated signal handler forces exit on the second signal), or run `pkill -9 -f "fidp_api\.worker|run_worker"`.
  - Inspect active Postgres transactions with `docker compose exec postgres psql -U fidp -d fidp -c "SELECT pid, state, wait_event_type, wait_event, left(query, 100) FROM pg_stat_activity WHERE datname = 'fidp';"` and requeue interrupted jobs with `UPDATE jobs SET status = 'queued', locked_by = NULL, locked_at = NULL WHERE status = 'running';`.
- **Frontend TypeScript error on new contract types:**
  - Ensure `json-schema-to-typescript` wrote to `apps/web/src/lib/contracts.d.ts` with `--unreachableDefinitions` (not `apps/web/contracts.d.ts`).
- **Batch upload returns HTTP 422:**
  - Batch intake (`processing_mode="batch"`) is only supported when the active provider in **Settings → Inference & Models** is `openai`, `anthropic`, or `google` (`openai_compatible` and `openrouter` require `realtime` mode).