# syntax=docker/dockerfile:1.7
FROM ghcr.io/astral-sh/uv:0.6.2-python3.13-bookworm-slim AS builder

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

# Install system build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy workspace dependency manifests
COPY pyproject.toml uv.lock ./
COPY packages/contracts/pyproject.toml packages/contracts/
COPY packages/core/pyproject.toml packages/core/
COPY apps/api/pyproject.toml apps/api/

# Install workspace dependencies without building source
RUN uv sync --frozen --no-install-project --no-dev --package fidp-api

# Copy source trees
COPY packages/contracts packages/contracts
COPY packages/core packages/core
COPY apps/api apps/api

# Sync project code into environment
RUN uv sync --frozen --no-dev --package fidp-api

# --- Runtime Stage ---
FROM python:3.13-slim-bookworm AS runtime

WORKDIR /app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    FIDP_STORAGE_DIR="/data/artifacts"

# Copy uv binary into runtime from the official image
COPY --from=ghcr.io/astral-sh/uv:0.6.2 /uv /usr/local/bin/uv

# Runtime dependencies only (libpq for psycopg binary fallback, curl for healthchecks)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Non-root service user
RUN groupadd -g 10001 fidp && \
    useradd -u 10001 -g fidp -s /bin/bash -m fidp && \
    mkdir -p /data/artifacts && \
    chown -R fidp:fidp /app /data/artifacts

COPY --from=builder --chown=fidp:fidp /app /app

USER fidp

EXPOSE 8000