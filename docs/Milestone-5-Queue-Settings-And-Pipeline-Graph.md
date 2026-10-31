# Milestone 5: Queue, Settings & Pipeline Graph

### 1. Strategic Context & Current Position

**Milestone 1 (Contracts & Scaffolding)**, **Milestone 2 (Geometry & Alignment)**, **Milestone 3 (Backend Pipeline)**, and **Milestone 4 (Frontend Core Workspace)** are closed:
* The 4-container production stack (`postgres:17-alpine`, `fidp_api`, `fidp_worker`, `fidp_web`) builds, boots cleanly, and mounts persistent volumes.
* Contract drift prevention is automated (`scripts/export_json_schema.py` $\leftrightarrow$ `json2ts` $\leftrightarrow$ `contracts.d.ts`).
* The async queue daemon (`worker.py`) and the LangGraph pipeline DAG reliably process native financial documents, pausing at `needs_review` with deterministic word-level provenance links ($\ge 95\%$).
* The synchronized frontend core workspace (`PdfViewport.tsx` $\leftrightarrow$ `MonacoJsonEditor.tsx` $\leftrightarrow$ `ReviewQueueSidebar.tsx` $\leftrightarrow$ `HitlToolbar.tsx`) passes end-to-end Playwright tests across word hit-testing, candidate cycling, keyboard review shortcuts, and HTTP 409 optimistic concurrency conflict resolution.

The system is now ready for **Milestone 5: Queue, Settings & Pipeline Graph**.

```
                           MILESTONE 5 OPERATOR JOURNEY & ADMIN ARCHITECTURE
                           
  ┌────────────────────────────────────────────────────────────────────────────────────────┐
  │                            Global Navigation & App Router                              │
  │                     (/queue, /documents/:id, /settings, /pipelines)                    │
  └───────────────────────────┬────────────────────────────────┬───────────────────────────┘
                              │                                │
            1. Triage & Bulk  │                                │ 2. Live Graph Monitoring /
               Actions        │                                │    Run Visualization
                              ▼                                ▼
       ┌───────────────────────────────┐              ┌───────────────────────────────┐
       │     Document Queue Page       │              │   Pipeline Visualizer DAG     │
       │                               │              │                               │
       │ • Virtualized paginated list  │   SSE Bus    │ • React Flow nodes & edges    │
       │ • Status / Type filter chips  │ <──────────> │ • Real-time node updates (SSE)│
       │ • Multi-file dropzone upload  │              │ • Re-run lineage & back edges │
       │ • Bulk retry/cancel/delete    │              │ • Live latency & cost metrics │
       └───────────────────────────────┘              └───────────────────────────────┘
                                      ▲                ▲
                                      │                │
                        3. Credentials│                │ 4. HITL Policies /
                           & Vault     │                │    Model Selection
                                ┌─────┴────────────────┴─────┐
                                │       Settings Page        │
                                │                            │
                                │ • Encrypted Provider Keys  │
                                │ • Model & Base URL Catalog │
                                │ • Per-field HITL Sliders   │
                                │ • Export Mappings & Formats│
                                └────────────────────────────┘
```

**M5 Exit Criterion:**  
A Playwright end-to-end browser test verifies the full operator journey:
1. Operator uploads a document via the drag-and-drop batch intake modal on the Queue page (`/queue`).
2. The document appears in the live queue table; status transitions (`queued` $\rightarrow$ `processing` $\rightarrow$ `needs_review`) update in real time via Server-Sent Events (SSE) without a full page refresh.
3. Operator navigates to the Settings page (`/settings`), adds a provider API key (masked with last-4 verification), and configures per-field HITL confidence thresholds.
4. Operator opens the Pipeline DAG visualizer (`/documents/:id/graph`) powered by React Flow; active nodes illuminate, live latencies update via SSE, and conditional re-run edges display properly.

---

### 2. Architectural Guardrails for Milestone 5

Before implementing UI and backend management routes, enforce these architectural rules:

1. **Write-Only Secrets in Settings:**  
   The client **must never** receive or store unencrypted API keys. The API only emits `ProviderCredentialView` (containing `last4` and `credential_id`). Forms write via `ProviderCredentialCreate` (`SecretStr`), which the backend Fernet vault (`CredentialVault`) encrypts before persistence.
2. **Deterministic Live-Stream Reconciliation (SSE with Reconnection):**  
   The frontend SSE hook (`usePipelineEvents`) must listen to `GET /api/v1/runs/{id}/events` using the `Last-Event-ID` header. When network dropouts occur, the client resumes stream playback using the event sequence counter without dropping pipeline node state transitions.
3. **No Direct DOM Mutations on React Flow Graph:**  
   All graph layouts must use the pure functional graph compiler (`buildFlowGraph(def, run)` in `apps/web/src/lib/flowGraph.ts`). React Flow renders nodes declaratively from the computed layout and incoming SSE events.
4. **Multi-Tenant Scoping for Queue Operations:**  
   Every queue query, filter, bulk action, and export operation must enforce `user_id` scoping in PostgreSQL (`DocumentRepository` and `JobRepository`). Cross-tenant bulk operations must be impossible at the database layer.

---

### 3. Milestone 5 Concrete Execution Plan

#### Work Package 1: Document Queue Dashboard & Batch Ingestion Dropzone
*Objective: Build the operational triage table for incoming and processed documents, supporting filtering, pagination, live status updates, and batch uploads.*

1. **Task 1.1: Document Queue Data Table (`apps/web/src/components/queue/DocumentQueueTable.tsx`)**
   * Connect to `GET /api/v1/documents` with server-side pagination, sorting (`DocumentSort`), and filtering (`DocumentStatus`, `DocumentType`, date ranges).
   * Render columns: filename, document type badge, status pill (`queued`, `processing`, `needs_review`, `approved`, `failed`), review summary chips (`pending`, `failed_checks`), and upload timestamp.
   * Multi-select checkboxes with bulk action trigger bar: **Retry**, **Cancel**, **Delete**, and **Approve**.
2. **Task 1.2: Batch Upload Dropzone Modal (`apps/web/src/components/queue/BatchUploadModal.tsx`)**
   * Multi-file drag-and-drop intake respecting `BootstrapResponse.upload_limits` validated by `makeUploadFormSchema()` (`apps/web/src/lib/schemas.ts`).
   * Per-file upload progress bar (`UploadItem`: 0–100%) posting to `POST /api/v1/documents` via multipart/form-data.
   * Document type override dropdown (`auto`, `bank_statement`, `invoice`) and processing priority slider.
3. **Task 1.3: Real-Time Queue Auto-Refresh via Global SSE**
   * Subscribe queue rows to global run and document status events (`DocumentStatusEvent`, `RunStatusEvent`) emitted over PostgreSQL `NOTIFY`.
   * Update individual row status and review summaries without re-fetching the entire table.

---

#### Work Package 2: Settings, Credentials Vault & HITL Policy Manager
*Objective: Build administrative control surfaces for LLM provider configuration, encrypted API key management, and configurable Human-In-The-Loop review thresholds.*

1. **Task 2.1: Provider Credentials Vault Manager (`apps/web/src/components/settings/CredentialsManager.tsx`)**
   * List configured credentials via `GET /api/v1/settings/credentials` displaying provider icon, label, and `last4` masked string.
   * Modal to add credentials using `credentialFormSchema`: validates provider choice (`openai`, `anthropic`, `google`, `openai_compatible`) and sends `POST /api/v1/settings/credentials`.
   * Revocation action calling `DELETE /api/v1/settings/credentials/{id}`.
2. **Task 2.2: LLM Model & Endpoint Selection Form (`apps/web/src/components/settings/ModelSettingsForm.tsx`)**
   * Configure active model per document type using `llmSelectionSchema`.
   * Dropdown populated dynamically from `BootstrapResponse.models` (`ModelCatalogEntry`), showing pricing per million tokens, structured output support, and context window limits.
   * Custom endpoint configuration for `openai_compatible` servers (Ollama, vLLM, LM Studio) validating `base_url`.
3. **Task 2.3: HITL Review Policy Editor (`apps/web/src/components/settings/HitlPolicyForm.tsx`)**
   * Slider for global confidence threshold (`confidence_threshold`: $0.0 - 1.0$).
   * Toggles for policy flags: `review_unlinked`, `review_ambiguous`, `review_fuzzy`, `review_failed_checks`, `auto_approve_when_clean`.
   * Dynamic table for per-field threshold overrides (`per_field_thresholds`) with RFC 6901 regex pattern validation (e.g., `/transactions/*/balance` $\rightarrow 0.99$).

---

#### Work Package 3: React Flow Pipeline DAG Visualizer
*Objective: Embed an interactive, real-time node graph visualizing the LangGraph processing DAG, node execution timings, errors, and conditional edges.*

1. **Task 3.1: React Flow Graph Canvas (`apps/web/src/components/pipeline/PipelineGraphView.tsx`)**
   * Mount `@xyflow/react` (React Flow) canvas displaying compiled nodes and edges from `buildFlowGraph(def, run)` (`apps/web/src/lib/flowGraph.ts`).
   * Custom node component (`PipelineNodeComponent.tsx`) rendering:
     * Node status badge (`pending`, `running`, `succeeded`, `failed`, `waiting_human`).
     * Real-time latency badge (e.g. `124ms`).
     * Error callout banner on failed nodes with retry button.
2. **Task 3.2: Re-run Lineage & Conditional Back-Edges**
   * Render curved dashed edges for conditional review branches (`needs_review`, `clean`, `approved`).
   * Animate active running edges with CSS dash-marching.
   * Display loopback edges for human-triggered re-runs (`hitl_gate` $\rightarrow$ `extract`).
3. **Task 3.3: Execution Metrics Panel (`apps/web/src/components/pipeline/RunMetricsPanel.tsx`)**
   * Token usage summary: input tokens, output tokens, cached tokens.
   * Total execution latency breakdown by node (`setup`, `geometry`, `extract`, `align`, `validate`).
   * Estimated run cost in USD computed via `compute_cost()` from catalog rates.

---

#### Work Package 4: Backend Settings & Bulk Queue Endpoints
*Objective: Implement missing backend API endpoints for settings persistence, credentials vaulting, and bulk document operations.*

1. **Task 4.1: Settings and Credentials Router (`apps/api/src/fidp_api/routers/settings.py`)**
   * `GET /api/v1/settings`: Fetch current user settings (`UserSettings`).
   * `PATCH /api/v1/settings`: Partial update for LLM preferences, UI settings, and HITL policy.
   * `GET /api/v1/settings/credentials`: Return active credentials as `ProviderCredentialView[]`.
   * `POST /api/v1/settings/credentials`: Encrypt and store API key in `provider_credentials` table via `CredentialVault`.
   * `DELETE /api/v1/settings/credentials/{id}`: Soft-delete or revoke stored credential.
2. **Task 4.2: Bulk Queue Actions Router (`apps/api/src/fidp_api/routers/documents.py`)**
   * `POST /api/v1/documents/bulk`: Handle `BulkActionRequest`:
     * `cancel`: Cancel pending queue jobs and set document status to `cancelled`.
     * `retry`: Re-enqueue failed documents.
     * `delete`: Soft-delete documents and cascade to artifacts.
     * `approve`: Bulk approve clean documents.
     * `rerun`: Reset and trigger new LangGraph runs.
3. **Task 4.3: Bootstrap Hydration Endpoint (`apps/api/src/fidp_api/routers/bootstrap.py`)**
   * `GET /api/v1/bootstrap`: Return `BootstrapResponse` hydrating the client on first load (user profile, upload limits, feature flags, pipeline catalog, model catalog).

---

#### Work Package 5: Navigation Shell, Client Routing & App Integration
*Objective: Unify the workspace, queue, settings, and graph views into a cohesive single-page application.*

1. **Task 5.1: App Navigation Shell (`apps/web/src/components/layout/AppShell.tsx`)**
   * Sidebar navigation bar with routes:
     * **Queue** (`/queue`): Intake and operational triage.
     * **Workspace** (`/documents/:id`): Split-pane review interface.
     * **Pipeline DAG** (`/documents/:id/graph`): React Flow live execution visualizer.
     * **Settings** (`/settings`): Admin configuration and credentials.
   * System health status badge in header polling `/api/health`.
2. **Task 5.2: Client-Side Router Integration (`apps/web/src/main.tsx`)**
   * Configure client routing via clean hash or browser history navigation.
   * Deep link support: `/documents/:id?pointer=/transactions/0/withdrawal` directly reveals and highlights target fields on load.

---

### 4. Milestone 5 Verification Gate: Playwright End-to-End Test Plan

Milestone 5 is declared complete when the following automated Playwright test passes cleanly:

```typescript
// apps/web/e2e/operator-journey.spec.ts
import { test, expect } from '@playwright/test'

test.describe('M5: Operator Journey & Queue Management', () => {
  test('full operator triage: upload -> queue monitoring -> settings -> graph visualization', async ({ page }) => {
    // 1. Navigate to Queue page
    await page.goto('/queue')
    await expect(page.locator('.queue-table')).toBeVisible()

    // 2. Open Batch Upload Modal and drop synthetic statement
    await page.getByRole('button', { name: 'Upload Documents' }).click()
    const fileChooserPromise = page.waitForEvent('filechooser')
    await page.locator('.dropzone-area').click()
    const fileChooser = await fileChooserPromise
    await fileChooser.setFiles({
      name: 'statement_batch_01.pdf',
      mimeType: 'application/pdf',
      buffer: Buffer.from('%PDF-1.4 mock pdf content'),
    })
    await page.getByRole('button', { name: 'Start Processing' }).click()

    // Assert: Document appears in queue with queued status
    const queueRow = page.locator('.queue-row').filter({ hasText: 'statement_batch_01.pdf' })
    await expect(queueRow).toBeVisible()
    await expect(queueRow.locator('.status-tag')).toContainText('queued')

    // 3. Simulate live SSE transition to needs_review
    await expect(queueRow.locator('.status-tag')).toContainText('needs_review', { timeout: 15_000 })

    // 4. Navigate to Settings page
    await page.goto('/settings')
    await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible()

    // Add API key in credentials manager
    await page.getByRole('button', { name: 'Add Credential' }).click()
    await page.getByLabel('Label').fill('Production OpenAI')
    await page.getByLabel('API Key').fill('sk-proj-testkey1234567890abcdef')
    await page.getByRole('button', { name: 'Save Key' }).click()

    // Assert: Key saved and masked with last4
    await expect(page.locator('.credential-row')).toContainText('cdef')

    // 5. Navigate to Pipeline Graph DAG visualizer
    await page.goto('/documents/doc_test_statement/graph')
    await expect(page.locator('.react-flow')).toBeVisible()

    // Assert: LangGraph nodes rendered in topological layers
    await expect(page.locator('.react-flow__node').filter({ hasText: 'Ingest PDF' })).toBeVisible()
    await expect(page.locator('.react-flow__node').filter({ hasText: 'Human review' })).toBeVisible()

    // Assert: HITL gate node shows waiting_human status
    const hitlNode = page.locator('.react-flow__node').filter({ hasText: 'Human review' })
    await expect(hitlNode.locator('.status-badge')).toContainText('waiting_human')
  })
})
```

---

### 5. Immediate Action Plan

To start Milestone 5 execution, proceed in this exact sequence:

| Step | Action | Deliverable |
| :--- | :--- | :--- |
| **1** | Build Backend Routers: `settings.py`, `bootstrap.py`, and bulk endpoints in `documents.py` | Complete administrative REST endpoints for settings, credentials, and bulk queue actions |
| **2** | Implement `DocumentQueueTable.tsx` and `BatchUploadModal.tsx` | Operational triage table with multi-file upload dropzone and live status chips |
| **3** | Implement `CredentialsManager.tsx` and `HitlPolicyForm.tsx` | Settings view managing encrypted provider keys and review thresholds |
| **4** | Build `PipelineGraphView.tsx` with React Flow DAG integration | Interactive DAG visualizer displaying LangGraph execution state and latencies |
| **5** | Build `AppShell.tsx` navigation shell and verify via Playwright | Unified application layout fulfilling the M5 operator journey exit gate |