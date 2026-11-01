# ADR-002: Deterministic Post-Hoc Alignment vs. Native LLM Bounding Box Generation

## Status
Accepted

## Context
Extracting document data requires linking JSON values back to exact coordinates in the PDF. Modern LLMs can be prompted to return bounding boxes, but native LLM coordinates suffer from hallucinations, spatial jitter, non-deterministic drift, and large token costs.

## Decision
We decouple **extraction** from **grounding**:
1. The LLM extracts clean structured JSON and optionally reports line IDs (`p1L12`).
2. The deterministic alignment engine (`fidp_core/aligner/`) performs post-hoc coordinate grounding using:
   - Dynamic Programming (monotone sequence alignment) for repeating table rows.
   - Text similarity and spatial proximity scoring for scalar metadata.
   - Exact word glyph bounding boxes extracted via `pdfplumber`.

## Consequences
- **Positive:** Coordinates are pixel-exact and immune to LLM hallucination.
- **Positive:** Lower LLM token consumption and latency.
- **Positive:** Re-alignment runs locally in the client in $< 10\text{ms}$ upon operator edits.
- **Negative:** Requires high-quality layout extraction (`pdfplumber` or OCR words).