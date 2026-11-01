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
import { Buffer } from 'node:buffer'
import { test, expect } from '@playwright/test'

// Shared Deterministic Fixtures
const MOCK_BOOTSTRAP = {
  version: '0.1.0',
  user: { user_id: 'usr_admin_default', display_name: 'Admin', role: 'admin' },
  settings: {
    user_id: 'usr_admin_default',
    default_document_type: 'auto',
    llm: { provider: 'openai', model: 'gpt-4o-mini', temperature: 0.0 },
    hitl: { confidence_threshold: 0.85 },
  },
  credentials: [],
  document_types: [],
  models: [
    { provider: 'openai', model: 'gpt-4o-mini', display_name: 'GPT-4o Mini' },
  ],
  pipelines: [
    {
      id: 'bank_statement.default',
      document_type: 'bank_statement',
      nodes: [
        { node_id: 'ingest', kind: 'ingest', label: 'Ingest PDF' },
        { node_id: 'geometry', kind: 'geometry', label: 'Geometry index' },
        { node_id: 'classify', kind: 'classify', label: 'Classify' },
        { node_id: 'extract', kind: 'extract', label: 'LLM extraction' },
        { node_id: 'align', kind: 'align', label: 'Align to PDF' },
        { node_id: 'validate', kind: 'validate', label: 'Validate' },
        { node_id: 'hitl_gate', kind: 'hitl_gate', label: 'Human review' },
        { node_id: 'export', kind: 'export', label: 'Export' },
      ],
      edges: [
        { source: 'ingest', target: 'geometry' },
        { source: 'geometry', target: 'classify' },
        { source: 'classify', target: 'extract' },
        { source: 'extract', target: 'align' },
        { source: 'align', target: 'validate' },
        { source: 'validate', target: 'hitl_gate', condition: 'needs_review' },
        { source: 'hitl_gate', target: 'export', condition: 'approved' },
      ],
    },
  ],
  upload_limits: { max_size_bytes: 25000000, max_batch: 20, allowed_mime_types: ['application/pdf'] },
  features: { auth_mode: 'local' },
}

const MOCK_RUN = {
  run_id: 'run_test_statement',
  document_id: 'doc_test_statement',
  status: 'waiting_human',
  nodes: [
    { node_id: 'ingest', kind: 'ingest', status: 'succeeded', metrics: { latency_ms: 12 } },
    { node_id: 'geometry', kind: 'geometry', status: 'succeeded', metrics: { latency_ms: 85 } },
    { node_id: 'classify', kind: 'classify', status: 'succeeded', metrics: { latency_ms: 15 } },
    { node_id: 'extract', kind: 'extract', status: 'succeeded', metrics: { latency_ms: 640, tokens_in: 1200, tokens_out: 420 } },
    { node_id: 'align', kind: 'align', status: 'succeeded', metrics: { latency_ms: 45 } },
    { node_id: 'validate', kind: 'validate', status: 'succeeded', metrics: { latency_ms: 10 } },
    { node_id: 'hitl_gate', kind: 'hitl_gate', status: 'waiting_human', metrics: { latency_ms: 2 } },
  ],
}

test.describe('M5: Operator Journey & Queue Management', () => {
  test.beforeEach(async ({ page }) => {
    let uploaded = false
    let currentStatus = 'queued'

    // Mock API Health Probe
    await page.route('**/api/health', async (route) => {
      await route.fulfill({ status: 200, json: { status: 'ok', version: '0.1.0', database: true, queue_depth: 0 } })
    })

    // Mock Document Queue List & Upload
    await page.route('**/api/v1/documents**', async (route) => {
      const method = route.request().method()
      if (method === 'POST') {
        uploaded = true
        setTimeout(() => {
          currentStatus = 'needs_review'
        }, 1200)

        await route.fulfill({
          status: 201,
          json: {
            document_id: 'doc_statement_batch_01',
            user_id: 'usr_admin_default',
            filename: 'statement_batch_01.pdf',
            size_bytes: 4096,
            sha256: 'abc987654321',
            status: 'queued',
            requested_type: 'bank_statement',
            uploaded_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
          },
        })
      } else if (method === 'GET') {
        const items = uploaded
          ? [
              {
                document_id: 'doc_statement_batch_01',
                user_id: 'usr_admin_default',
                filename: 'statement_batch_01.pdf',
                size_bytes: 4096,
                sha256: 'abc987654321',
                status: currentStatus,
                requested_type: 'bank_statement',
                uploaded_at: new Date().toISOString(),
                updated_at: new Date().toISOString(),
              },
            ]
          : []
        await route.fulfill({ status: 200, json: { items, total: items.length } })
      }
    })

    // Mock Settings & Credentials Vault
    const credentials: any[] = []

    await page.route('**/api/v1/settings/credentials**', async (route) => {
      const method = route.request().method()
      if (method === 'POST') {
        const body = route.request().postDataJSON()
        const cred = {
          credential_id: 'cred_mock_1',
          provider: body.provider,
          label: body.label,
          last4: body.api_key.slice(-4),
          status: 'active',
          created_at: new Date().toISOString(),
        }
        credentials.push(cred)
        await route.fulfill({ status: 201, json: cred })
      } else {
        await route.fulfill({ status: 200, json: credentials })
      }
    })

    // Match exact /api/v1/settings without shadowing /credentials subroutes
    await page.route(/\/api\/v1\/settings(\?.*)?$/, async (route) => {
      await route.fulfill({ status: 200, json: MOCK_BOOTSTRAP.settings })
    })

    // Mock Bootstrap Hydration to include the saved credentials
    await page.route('**/api/v1/bootstrap', async (route) => {
      await route.fulfill({
        status: 200,
        json: {
          ...MOCK_BOOTSTRAP,
          credentials,
        },
      })
    })

    // Mock Pipeline Run Detail
    await page.route('**/api/v1/runs/**', async (route) => {
      await route.fulfill({ status: 200, json: MOCK_RUN })
    })
  })

  test('full operator journey: upload -> queue monitoring -> settings -> graph visualization', async ({ page }) => {
    // 1. Navigate to Queue page
    await page.goto('/queue')
    await expect(page.locator('.queue-table')).toBeVisible()

    // 2. Open Batch Upload Dropzone Modal and upload synthetic statement
    await page.getByRole('button', { name: 'Upload Documents' }).click()
    const fileChooserPromise = page.waitForEvent('filechooser')
    await page.locator('.dropzone-area').click()
    const fileChooser = await fileChooserPromise
    await fileChooser.setFiles({
      name: 'statement_batch_01.pdf',
      mimeType: 'application/pdf',
      buffer: Buffer.from('%PDF-1.4 mock pdf content for operator journey'),
    })
    await page.getByRole('button', { name: 'Start Processing' }).click()

    // Assert: Document appears in queue with queued status
    const queueRow = page.locator('.queue-row').filter({ hasText: 'statement_batch_01.pdf' })
    await expect(queueRow).toBeVisible()
    await expect(queueRow.locator('.status-tag')).toContainText('queued')

    // 3. Status transitions to needs_review
    await expect(queueRow.locator('.status-tag')).toContainText('needs_review', { timeout: 15_000 })

    // 4. Navigate to Settings page via AppShell sidebar navigation
    await page.getByRole('button', { name: 'Settings' }).click()
    await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible()

    // Add API key in credentials manager
    await page.getByRole('button', { name: 'Add Credential' }).click()
    await page.getByLabel('Label').fill('Production OpenAI')
    await page.getByLabel('API Key').fill('sk-proj-testkey1234567890abcdef')
    await page.getByRole('button', { name: 'Save Key' }).click()

    // Assert: Credential persisted and masked with last-4 string
    await expect(page.locator('.credential-row')).toContainText('cdef')

    // 5. Navigate to Pipeline Graph DAG Visualizer
    await page.goto('/documents/doc_test_statement/graph')
    await expect(page.locator('.react-flow')).toBeVisible()

    // Assert: Topological DAG nodes rendered in canvas
    await expect(page.locator('.react-flow__node').filter({ hasText: 'Ingest PDF' })).toBeVisible()
    await expect(page.locator('.react-flow__node').filter({ hasText: 'Human review' })).toBeVisible()

    // Assert: HITL gate node indicates waiting_human execution state
    const hitlNode = page.locator('.react-flow__node').filter({ hasText: 'Human review' })
    await expect(hitlNode.locator('.status-badge')).toContainText('waiting_human')
  })

  test('deep link navigation with target JSON pointer', async ({ page }) => {
    // Intercept workspace endpoints for direct deep-link entry
    await page.route('**/api/v1/documents/doc_deep_link', async (route) => {
      await route.fulfill({
        status: 200,
        json: {
          record: {
            document_id: 'doc_deep_link',
            user_id: 'usr_admin_default',
            filename: 'deep_link_doc.pdf',
            size_bytes: 1024,
            sha256: 'abc',
            status: 'needs_review',
            uploaded_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
          },
          artifacts: [],
        },
      })
    })

    await page.route('**/api/v1/documents/doc_deep_link/result*', async (route) => {
      await route.fulfill({
        status: 200,
        json: {
          result_id: 'res_dl_1',
          document_id: 'doc_deep_link',
          run_id: 'run_dl_1',
          version: 1,
          schema_version: '1.0',
          document_type: 'bank_statement',
          created_at: new Date().toISOString(),
          created_by: 'system',
          document_info: {},
          extraction: {
            transactions: [{ date: '2023-04-24', withdrawal: '344.22' }],
          },
          field_meta: {
            '/transactions/0/withdrawal': { node_id: 'n_01', confidence: 0.95 },
          },
          node_ids: { '/transactions/0/withdrawal': 'n_01' },
          provenance: {
            links: {
              '/transactions/0/withdrawal': {
                node_id: 'n_01',
                status: 'exact',
                spans: [{ page: 1, word_ids: ['w1'], rects: [[10, 10, 50, 20]] }],
              },
            },
          },
        },
      })
    })

    // Navigate directly with query parameter deep link
    await page.goto('/documents/doc_deep_link?pointer=/transactions/0/withdrawal')
    await expect(page.locator('.monaco-editor')).toBeVisible()

    // Assert: Monaco highlights the selected target line immediately
    await expect(page.locator('.monaco-editor .selected-json-line')).toBeVisible()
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