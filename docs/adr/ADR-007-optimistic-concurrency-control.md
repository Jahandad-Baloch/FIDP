# ADR-007: Optimistic Concurrency Control (HTTP 409) for Document Versioning

## Status
Accepted

## Context
Multiple human reviewers or automated re-run jobs may update an extraction simultaneously. Overwriting edits without notification risks silent data loss.

## Decision
We enforce optimistic concurrency control via integer versioning:
- Every save request (`SaveResultRequest`) supplies `base_version`.
- Database update verifies that `base_version == current_version`.
- On version mismatch, the API rejects the request with **HTTP 409 Conflict**.
- The review interface (`ConflictModal.tsx`) visualizes diffs and offers overwrite or reload resolution.

## Consequences
- **Positive:** Zero silent overwrite of human corrections.
- **Positive:** Clean append-only audit trail in the `corrections` table.