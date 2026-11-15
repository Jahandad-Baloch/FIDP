#!/usr/bin/env bash
set -e

echo "1. Starting PostgreSQL..."
docker compose up -d postgres

echo "2. Waiting for DB readiness..."
until docker compose exec -T postgres pg_isready -U fidp -d fidp > /dev/null 2>&1; do
  sleep 0.5
done

echo "3. Applying Seed Data & Schema..."
uv run python -m fidp_api.db.seed

echo "4. Launching API & Worker in parallel..."
# Runs both in one terminal; killing this terminal stops both
uv run uvicorn fidp_api.main:app --host 0.0.0.0 --port 8000 --reload &
API_PID=$!

uv run python -m fidp_api.worker &
WORKER_PID=$!

trap "kill $API_PID $WORKER_PID; exit" SIGINT SIGTERM EXIT
wait