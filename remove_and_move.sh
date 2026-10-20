#!/usr/bin/env bash
# Run from the repo root AFTER copying new_files/ over it. Use git mv/rm so history is kept.
set -euo pipefail
git rm -f apps/api/__init__.py
git rm -f packages/contracts/src/fidp_contracts/pipeline/pipeline_state.py
git rm -f packages/contracts/src/fidp_contracts/webhook_signing.py        # now in fidp_core
git rm -f packages/contracts/src/fidp_contracts/contracts.d.ts            # now apps/web/contracts.d.ts
git rm -f packages/core/src/fidp_core/aligner/test_aligner.py || true     # now eval/tests/test_aligner_e2e.py
