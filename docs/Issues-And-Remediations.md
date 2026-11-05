# Codebase & Architecture Review: FIDP (Financial Intelligent Document Processing)

---

## 1. Executive Summary & Architectural Overview

The FIDP (Financial Intelligent Document Processing) monorepo implements a decoupled, grounded architecture for native financial PDF extraction. Its central design thesis—**deterministic spatial grounding, decoupled provenance, and strict contract typing**—represents a strong departure from naive end-to-end multimodal LLM pipelines that hallucinate bounding box coordinates.

The system is organized into a clean Python/TypeScript workspace:
- `packages/contracts`: Pydantic wire models, RFC 6901 JSON pointer bindings, and TypeScript contract definitions.
- `packages/core`: Pure domain logic containing spatial layout adapters, dynamic programming sequence alignment (`monotone_match`), deterministic arithmetic validators, and review queue heuristics.
- `apps/api`: FastAPI ingestion gateway, PostgreSQL SKIP LOCKED job queue, and LangGraph-based state machine.
- `apps/web`: React 19 / Vite workspace with dual Monaco editor and PDF.js canvas, synchronized via an ambient selection bus.
- `eval`: Synthetic PDF benchmark generators and IoU/recall scoring harness.

While the mathematical alignment engine (`monotone_match`) and contract models are well-specified, the implementation suffers from **critical lifecycle gaps, silent failure handling, rigid LLM abstractions, broken real-time streaming routes, and incomplete frontend ergonomics**.

---

## 2. Recommendations & Remediation Plan

### Phase 1: Critical Operational & Pipeline Fixes
1. **Pipeline Error Handling & Document Status Transition:**
   - In `execute_process_document` (`worker.py`), inspect `final_state.error`. If set, update `doc.status = DocumentStatus.FAILED`, copy `final_state.error` into `doc.error`, and re-raise or call `queue.fail()` rather than `queue.complete()`.
   - Update `audit_node` and `runner.run()` to preserve provider error details instead of collapsing them into a generic `INTERNAL` error.
2. **Storage Path Resolution:**
   - Modify `LocalStorage._resolve_path()` to handle both relative storage roots and absolute Docker volume paths, normalizing host vs container mount points.
3. **Use Realistic Seed Documents:**
   - In `apps/api/src/fidp_api/db/seed.py`, replace `_make_dummy_pdf()` with `fidp_eval.synthetic.statement.make_pdf()` to ensure seeded documents contain valid, renderable transaction tables.

### Phase 2: LLM Provider & Reasoning Upgrades
1. **Dynamic Model Specification:**
   - Update `ModelSettingsForm.tsx` to support a searchable combobox or free-text input for model names.
   - Respect user settings during document intake in `upload_document` by reading `UserSettings.llm` rather than hardcoding `gpt-6-luna`.
2. **Reasoning Parameters & Response Extraction:**
   - Extend `LlmSelection` in `fidp_contracts` with `reasoning_effort: Literal["none", "low", "medium", "high"] | None` and `thinking_budget: int | None`.
   - Update `OpenAICompatibleAdapter` to omit `temperature` when using reasoning models, or support vendor-specific payloads.
   - Update `OpenAICompatibleAdapter` to check `msg.get("reasoning")` and `msg.get("reasoning_content")`. Strip leading `<think>...</think>` XML blocks from `content` before passing strings to `json.loads`.
   - Add `reasoning: str | None` to `LlmResponse` and `LlmCallRecord` to retain thought traces in database audit logs.

### Phase 3: Real-Time Events & Distributed Checkpointing
1. **Global SSE Channel for Queue Updates:**
   - Add a dedicated `/api/v1/events` endpoint for global workspace notifications (`document_status`, `run_status`).
   - Emit PostgreSQL notifications on `document_status` transitions when documents change state.
2. **Postgres Checkpointer for LangGraph:**
   - Replace `MemorySaver` in `PipelineRunner` with a persistent checkpointer (e.g., `PostgresSaver`) so graph execution can be paused in worker processes and resumed by the API gateway.

### Phase 4: Frontend Usability & Ergonomics
1. **Interactive Layout Controls:**
   - Integrate a split-pane layout manager (such as `react-resizable-panels`) to allow operators to adjust proportions or collapse the JSON editor and sidebar.
2. **Viewer Enhancements:**
   - Expose zoom controls (Zoom In, Zoom Out, Reset, Fit Width) and rotation toggles in `PdfViewport`.
   - Add visual error banners in `PdfViewport` when PDF network requests or rendering tasks fail.
3. **Fix Manual Linking:**
   - In `applyManualLink`, calculate bounding box unions from `LayoutPageSlice.words` for the selected `wordIds`, populating non-empty `rects` to display valid SVG highlights and satisfy contract validators.
4. **Trigger Realignment on Edit:**
   - Connect `alignmentPending` to `POST /api/v1/documents/{id}/realign` (or execute client-side realignment via `realign()` from `packages/core`) so bounding box highlights update dynamically when values are edited.

---

## 3. Remedies Implemented
### Phase 1 Resolution of Critical Subsystem Issues

Updated code resolving the **Critical** failure modes identified in the codebase:
1. **Worker / Queue (`worker.py` & `runner.py`)**: Error-swallowing bug where caught pipeline exceptions did not propagate to the document record, leaving documents in `processing` indefinitely while marking queue jobs as `succeeded`.
2. **Storage (`storage.py` & `settings.py`)**: Path traversal false positives triggered when URIs generated in Docker (`/data/artifacts/...`) are read in host environments (or vice versa), resulting in HTTP 500 errors on artifact file requests.
3. **Alignment Blocks**: Associated contract and pipeline updates across `documents.py` (transitions and dynamic user settings), `audit.py` (error preservation), `fake.py` (doctype-aware mock payloads), and `seed.py` (renderable PDF fixtures).


### Phase 2 Architectural Upgrades Overview

1. **Reasoning & Chain-of-Thought Pipeline**:
   - Extended `LlmSelection` with `reasoning_effort` (`none`, `low`, `medium`, `high`, `xhigh`, `max`) and `thinking_budget` (Anthropic/Gemini/OpenRouter style).
   - Upgraded `OpenAICompatibleAdapter` to automatically omit or adjust `temperature` when reasoning models are engaged (preventing HTTP 400 errors from OpenAI `o1`/`o3-mini`).
   - Added Structured Outputs support with `response_format: {"type": "json_schema", ...}` referencing the Pydantic model's schema.
   - Built thought extraction in `OpenAICompatibleAdapter` that captures thoughts from `msg.reasoning`, `msg.reasoning_content`, and regex-extracted in-band `<think>...</think>` tags, stripping XML blocks before JSON parsing to avoid corrupt syntax errors.
   - Persisted reasoning traces and reasoning token metrics into `LlmResponse`, `LlmCallRecord`, and the database (`LlmCallRow`).
2. **OpenTelemetry & Tracing Integration**:
   - Added constants `TRACING_ATTR_REASONING = "fidp.llm.reasoning"` and `TRACING_ATTR_REASONING_TOKENS = "fidp.llm.reasoning_tokens"`.
3. **Dynamic Model Specification in Frontend**:
   - Upgraded `ModelSettingsForm.tsx` to support both catalog quick-selection and free-form custom model text input (e.g. `deepseek/deepseek-r1`, `anthropic/claude-3-7-sonnet`, `meta-llama/llama-3.3-70b-instruct`).
   - Aligned Zod schema `llmSelectionSchema` and `contracts.d.ts`.
   - Updated `upload_document` and bulk action routers to read the operator's configured `UserSettings.llm` dynamically.


### Phase 3 Key Architectural Enhancements

1. **Global & Run-Specific SSE Broadcasting**:
   - Created a centralized notification publisher (`publish_event`) that routes events over PostgreSQL `NOTIFY` across `fidp_global_events`, `run_events`, and targeted `run_events_{run_id}` channels.
   - Updated `apps/api/src/fidp_api/routers/events.py` to expose:
     - `/api/v1/events` (and `/api/v1/runs/events` alias used by `DocumentQueueTable.tsx`) for global workspace events (`document_status`, `run_status`, `result_updated`, `artifact_ready`).
     - `/api/v1/runs/{run_id}/events` for live DAG node updates (`node_update`, `run_status`).
   - Wired `DocumentStatusEvent` and `RunStatusEvent` into document ingestion, node transitions, pipeline errors, and HITL resume actions.
2. **Distributed Checkpointer for LangGraph**:
   - Replaced pure in-memory checkpointing with a persistent checkpointer factory in `apps/api/src/fidp_api/pipeline/runner.py`.
   - Uses `langgraph.checkpoint.postgres.PostgresSaver` when running on PostgreSQL, allowing the API gateway and background worker containers to share and resume execution states across processes.
   - Falls back gracefully to `MemorySaver` when running in local development or unit test environments (SQLite).


#### Verification & Testing
1. **Queue Real-Time Sync**: When a document is uploaded, processed, or reviewed, `DocumentQueueTable.tsx` receives `document_status` events instantly over `/api/v1/runs/events` and updates row badges without polling.
2. **DAG Real-Time Sync**: `PipelineGraphView.tsx` connecting to `/api/v1/runs/{run_id}/events` receives streaming `node_update` payloads, animating active nodes and showing sub-second completion latencies.
3. **Cross-Container Checkpoint Continuity**: The worker container checkpoints graph state into PostgreSQL via `PostgresSaver`. If the worker restarts or API queries the graph, execution state is preserved.

### Phase 4 Key Architectural Enhancements

1. **Backend Realignment & Manual Link Endpoints (`routers/results.py`, `api.ts`)**:
   - Added `POST /api/v1/documents/{document_id}/realign` to execute targeted search (`row -> page -> document`) via `fidp_core.aligner.realign` upon field editing.
   - Added `POST /api/v1/documents/{document_id}/manual-link` to produce canonical `Link` models with exact line-wrapped bounding boxes.
2. **Fixed Manual Linking (`ManualLinkDialog.tsx`, `draftStore.ts`)**:
   - Resolved the `rects: []` bug. Words are grouped by physical line to compute line union bounding boxes `[x0, top, x1, bottom]`, satisfying contract validation and immediately rendering SVG highlight overlays.
3. **Interactive PDF Viewport (`PdfViewport.tsx`, `viewer.css`)**:
   - Added interactive controls: **Zoom In**, **Zoom Out**, **100% Reset**, **Fit to Width**, and **90° Clockwise Rotation**.
   - Added a visual error overlay with details and a retry trigger when PDF downloads or canvas rendering tasks fail.
4. **Interactive Resizable & Collapsible Layout (`App.tsx`, `App.css`)**:
   - Implemented resizable split panes with a draggable divider handle.
   - Added collapse toggles for the Monaco JSON editor and the Review Queue sidebar.


### Verification & Testing
1. **Interactive Realignment on Edit**: When an operator modifies a value in Monaco or via the Review sidebar, `updateValue()` calls `POST /api/v1/documents/{id}/realign`. The bounding box shifts immediately to the matching text cell on the PDF canvas.
2. **Fixed Manual Linking**: Selecting arbitrary text on the PDF and linking to a field produces non-empty, line-wrapped bounding rectangles (`rects`), satisfying contract validation and rendering an SVG highlight rectangle.
3. **Ergonomic Viewer Controls**: The PDF toolbar features responsive buttons for **Zoom In/Out**, **Fit to Width**, and **90° Rotation**, while network/render failures show an in-place error banner with a retry button.
4. **Flexible Workspace**: Operators can drag the split divider to change PDF vs JSON proportions or collapse the editor and review queue to maximize view area.

---

## 4. Verification & Testing
