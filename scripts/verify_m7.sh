#!/usr/bin/env bash
# scripts/verify_m7.sh - Automated Milestone 7 verification gate
set -euo pipefail

echo "================================================================="
echo "       FIDP Milestone 7: Final Automated Verification Gate       "
echo "================================================================="

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

echo ""
echo "--> Step 1: Monorepo Quality, Formatting & Static Type Checks..."
uv run ruff check .
uv run ruff format --check .
uv run mypy . --exclude-gitignore
(cd apps/web && npm run type-check)

echo ""
echo "--> Step 2: Security, Secret Leaks, PII & License Compliance Audits..."
uv run python scripts/audit_pii_and_secrets.py
uv run python scripts/check_licenses.py

echo ""
echo "--> Step 3: Wire Schema & Contract Synchronization Verification..."
uv run python scripts/export_json_schema.py --check

echo ""
echo "--> Step 4: Backend, Domain Core, and Air-Gap Test Suites..."
uv run pytest

echo ""
echo "--> Step 5: Gold Benchmark Datasets & Scorecard Generation..."
uv run python -m fidp_eval.synthetic.invoice eval/datasets
uv run python -m fidp_eval.synthetic.statement eval/datasets
uv run python -m fidp_eval eval/datasets/bank_statement_gold.json --iou 0.5 --out eval/reports/bank_statement_scorecard.md
uv run python -m fidp_eval eval/datasets/invoice_gold.json --iou 0.5 --out eval/reports/invoice_scorecard.md
uv run pytest eval/tests/test_benchmark_regression.py

echo ""
echo "--> Step 6: Playwright End-to-End Browser Operator Test..."
(cd apps/web && npx playwright test)

echo ""
echo "================================================================="
echo "✅ MILESTONE 7 VERIFICATION COMPLETE: ALL GATES PASSED CLEANLY"
echo "================================================================="