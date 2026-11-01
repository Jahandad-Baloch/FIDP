# ADR-003: Pointer-Keyed Decoupled Provenance Maps with Node Identity Stability

## Status
Accepted

## Context
Document provenance must track where each JSON leaf originates in the PDF without polluting the underlying business extraction schema. Review interfaces also require stable identities when array items are reordered or edited.

## Decision
1. Provenance is decoupled into a standalone sidecar map: `ProvenanceMap.links` indexed by **RFC 6901 JSON Pointers** (e.g., `/line_items/0/amount`).
2. Every addressable field receives a stable UUID node identity (`n_xxxxxxxxxx`) stored in `ExtractionResult.node_ids`.
3. Array mutations trigger deterministic pointer re-keying (`apps/web/src/lib/rekey.ts`) rather than discarding provenance.

## Consequences
- **Positive:** The extraction JSON payload matches domain schema without coordinate pollution.
- **Positive:** Provenance maps survive array mutations without losing history.