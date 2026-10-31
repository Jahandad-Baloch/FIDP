# Milestone 4: Frontend Core Workspace

### 1. Strategic Context & Current Position

**Milestone 1 (Contracts & Scaffolding)**, **Milestone 2 (Geometry & Alignment)**, and **Milestone 3 (Backend Pipeline)** are officially closed:
* The 4-container production stack (`postgres:17-alpine`, `fidp_api`, `fidp_worker`, `fidp_web`) builds, boots cleanly, and mounts persistent volumes.
* Contract drift prevention is automated (`scripts/export_json_schema.py` $\leftrightarrow$ `json2ts` $\leftrightarrow$ `contracts.d.ts`).
* The async queue daemon (`worker.py`) and the LangGraph pipeline DAG (`ingest` $\rightarrow$ `geometry` $\rightarrow$ `classify` $\rightarrow$ `extract` $\rightarrow$ `align` $\rightarrow$ `validate` $\rightarrow$ `hitl_gate`) reliably process native financial documents, pausing at `needs_review` with arithmetic checks and $\ge 95\%$ deterministic word-level provenance links.

The system is now ready for **Milestone 4: Frontend Core Workspace**.

```
                           MILESTONE 4 WORKSPACE SYNCHRONIZATION
                           
  ┌────────────────────────────────────────────────────────────────────────────────────────┐
  │                               Cross-Pane Selection Bus                                 │
  │                    (apps/web/src/lib/selection.ts + provenance.ts)                     │
  │   • Single Source of Truth        • Origin Tracking (origin != target)                 │
  │   • Candidate Cycling (ambiguity) • Pulse & Reveal Coordinates                         │
  └───────────────────────────┬────────────────────────────────┬───────────────────────────┘
                              │                                │
            1. Click Word /   │                                │ 2. Scroll to Line /
               Cycle Ambiguity│                                │    Show Gutter Badge
                              ▼                                ▼
       ┌───────────────────────────────┐              ┌───────────────────────────────┐
       │        PDF Viewer Pane        │              │       Monaco JSON Pane        │
       │                               │              │                               │
       │ • Canvas / PDF.js Layer       │  Bi-Direct   │ • Monaco Editor Instance      │
       │ • SVG Highlight Overlays      │ <──────────> │ • json-source-map Pointer AST │
       │ • Hover / Context Boundaries  │    Sync      │ • Inline Diagnostic Markers   │
       │ • Manual Link Drag-Select     │              │ • Undo / Redo History Stack   │
       └───────────────────────────────┘              └───────────────────────────────┘
                                      ▲                ▲
                                      │                │
                        3. Review Jump│                │ 4. Inline Edit /
                                      │                │    Array Mutation
                                ┌─────┴────────────────┴─────┐
                                │    Review Queue Sidebar    │
                                │   (apps/web/src/lib/       │
                                │       review.ts)           │
                                │ • Filter Pending / Ambigu  │
                                │ • Re-align on Mutation     │
                                │ • Save & Resume Gate       │
                                └────────────────────────────┘
```

**M4 Exit Criterion:**  
A Playwright end-to-end browser test verifies:
1. Clicking a word in the PDF viewer scrolls the Monaco editor to the exact line/column of the target JSON pointer.
2. Clicking a property in the JSON editor highlights the source PDF bounding box and pulses the highlight.
3. Editing an array item remaps pointers correctly without link corruption.
4. Saving a modified result version succeeds or handles optimistic concurrency conflicts (HTTP 409) with a conflict modal.

---

### 2. Architectural Guardrails for Milestone 4

Before writing UI and interaction code, enforce these architectural rules:

1. **Strict Origin Tracking on the Selection Bus:**  
   To prevent infinite scroll and event loops between the PDF and JSON panes, the pane that initiated the interaction must set `origin: 'pdf'` or `origin: 'json'`. A pane **must never** scroll, pulse, or re-render in response to an action that originated from itself (`shouldReveal(state, pane)` in `selection.ts`).
2. **Never Edit Generated Contracts:**  
   `apps/web/src/lib/contracts.d.ts` is generated directly from Python wire contracts. Never edit it manually. If wire shapes change, run:
   ```bash
   uv run python scripts/export_json_schema.py build/contracts.schema.json
   cd apps/web && npm run gen:contracts
   ```
3. **Pointer Rekeying Invariant on Array Mutation:**  
   Every local edit, row insertion, deletion, or movement inside arrays (`/transactions/*`, `/line_items/*`) mutates JSON array indices. The client **must** pass dirty pointers and provenance maps through `remapPointer()` / `remapRecord()` / `remapPointers()` (`rekey.ts`) on every keystroke/operation to maintain link integrity before re-alignment.
4. **Deterministic Client/Server Parity for HITL Rules:**  
   The TypeScript review queue computation (`apps/web/src/lib/review.ts`) must remain 100% parity-checked against `fidp_core/review.py` via golden parity tests (`npm test review.parity.test.ts`).
5. **Lazy Per-Page Asset Streaming:**  
   Never fetch full-document layout indexes at once. The frontend must fetch the lightweight `LayoutManifest` first, then stream gzipped `LayoutPageSlice` chunks on demand per active viewport page (`GET /api/v1/artifacts/{id}/layout?page=N`).

---

### 3. Milestone 4 Concrete Execution Plan

#### Work Package 1: Canvas PDF Viewer & Highlight Overlay Layer
*Objective: Render high-fidelity native PDF pages using PDF.js and project SVG bounding-box overlays for word, row, and ambiguity candidate spans.*

1. **Task 1.1: PDF.js Viewer Engine (`apps/web/src/components/viewer/PdfViewport.tsx`)**
   * Configure `pdfjs-dist/legacy/build/pdf` worker with canvas rendering and page virtualization (only render visible pages + 1 buffer).
   * Implement smooth zoom ($50\% - 300\%$), page rotation ($0^\circ, 90^\circ, 180^\circ, 270^\circ$), and viewport DPI scaling for retina screens.
2. **Task 1.2: Canvas / SVG Highlight Overlay Layer (`apps/web/src/components/viewer/HighlightLayer.tsx`)**
   * Read layout rects from `LayoutPageSlice` (`words`, `lines`, `tables`).
   * Map layout coordinates (PDF points, top-left origin) to rendered canvas pixels.
   * Render SVG highlights categorized by `HighlightKind`:
     * `selected`: Target field highlight (green: exact, amber: fuzzy, purple: ambiguous).
     * `row`: Semi-transparent full-width table row bounding band.
     * `context`: Sibling fields belonging to the same object.
     * `candidate`: Dashed alternative spans for ambiguous links.
   * Apply CSS pulse animation (`pulse: true`) when revealed from the JSON editor or review queue.
3. **Task 1.3: Hit-Testing and Word Interaction Handler (`apps/web/src/components/viewer/InteractionLayer.tsx`)**
   * Implement `hitTest(page, x, y)`: detect clicked word or table row.
   * On word click: resolve candidates via `candidatesAtWord(wordIndex, wordId)`.
   * Dispatch `clickWords` to the selection store; handle candidate cycling on repeated clicks.
   * Drag-to-select word mechanism for manual linking (`ManualLinkDraft`).

---

#### Work Package 2: Monaco JSON Editor & Bidirectional Pointer Synchronization
*Objective: Embed Monaco Editor, index JSON offsets to RFC 6901 pointers, and synchronize cursor position with PDF highlights.*

1. **Task 2.1: Monaco Integration & Schema Decoration (`apps/web/src/components/editor/MonacoJsonEditor.tsx`)**
   * Embed `@monaco-editor/react` configured for JSON with dark/light theme sync.
   * Configure JSON schema validation against `BankStatementExtraction` or `InvoiceExtraction` using Monaco language defaults.
   * Render gutter badges for review items and validation warnings.
2. **Task 2.2: Bidirectional Pointer Offset Indexer (`apps/web/src/lib/jsonPointerMap.ts`)**
   * Integrate `json-source-map` to build a two-way lookup table:
     * `pointer -> { line, column, length }` (JSON pointer to editor line).
     * `offset -> pointer` (cursor position to target JSON pointer).
3. **Task 2.3: Cursor & Selection Synchronization Handlers**
   * On editor cursor move / click: resolve leaf pointer; if different from current selection, dispatch `select` with `origin: 'json'`.
   * On incoming selection from PDF/Review (`shouldReveal(state, 'json') === true`):
     * Resolve Monaco line/column from pointer.
     * Scroll Monaco viewport to center line with smooth animation.
     * Add temporary CSS line highlight decoration (`selected-json-line`).

---

#### Work Package 3: Inline Draft Management, Array Rekeying & Undo/Redo
*Objective: Enable live editing of extraction JSON with non-destructive undo/redo and robust pointer preservation across array mutations.*

1. **Task 3.1: Editor Draft State Slice (`apps/web/src/lib/stores/draftStore.ts`)**
   * Implement `EditorDraft`:
     * `workingJson`: Current in-memory editable JSON.
     * `baseVersion`: Optimistic-concurrency version tracker.
     * `dirtyPointers`: Set of modified pointers.
     * `undo` / `redo` stacks using RFC 6902 JSON Patch ops (`patch`, `inverse`).
2. **Task 3.2: Array Mutation Rekeying Integration**
   * Connect `remapRecord` and `remapPointers` (`rekey.ts`):
     * When reviewer inserts, deletes, or moves transactions/line items, remap:
       * `field_meta`
       * `provenance.links`
       * `node_ids`
       * `dirtyPointers`
       * `alignmentPending`
3. **Task 3.3: Local Re-Alignment Trigger**
   * When a value is edited, mark pointer in `alignmentPending`.
   * Execute lightweight client re-alignment against `LayoutPageSlice` words or query `POST /api/v1/align/realign` for local cell re-binding.

---

#### Work Package 4: Review Queue Sidebar & Manual Linking Modal
*Objective: Build the reviewer triage workflow, permitting rapid verification, field confirmation, and manual span assignments.*

1. **Task 4.1: Review Queue Sidebar UI (`apps/web/src/components/review/ReviewQueueSidebar.tsx`)**
   * Render triage list derived from `computeReviewItems(result, policy)` (`review.ts`).
   * Group items by reason badges: `low_confidence`, `unlinked`, `ambiguous`, `failed_check`.
   * Keyboard shortcuts:
     * `J` / `K`: Jump to next / previous review item.
     * `C`: Confirm item (sets `review_state: 'confirmed'`).
     * `E`: Focus Monaco editor on current pointer.
     * `1` - `4`: Select ambiguity candidate $1..4$.
2. **Task 4.2: Ambiguity Resolution Picker**
   * When an item has status `ambiguous`, render alternative candidate groups with scores.
   * Clicking a candidate group updates selection, pulses that candidate's span in the PDF, and allows 1-click binding.
3. **Task 4.3: Manual Linking Modal & API Hook (`apps/web/src/components/viewer/ManualLinkDialog.tsx`)**
   * When words are drag-selected in the PDF that belong to no node:
     * Display floating popover: "Link selected text to field...".
     * Provide searchable dropdown of unlinked / pending fields.
     * On submit: invoke `POST /api/v1/align/manual`, assigning word IDs to the field with status `manual` and confidence `1.0`.

---

#### Work Package 5: Save Handshake, Optimistic Concurrency & Conflict Modal
*Objective: Persist reviewer edits to PostgreSQL, handle version conflicts gracefully, and resume paused LangGraph runs.*

1. **Task 5.1: Save Result API Integration (`apps/web/src/lib/api.ts`)**
   * Implement `saveResult(documentId, draft)`:
     * Sends `SaveResultRequest`: `base_version`, `extraction`, `field_meta`, `node_ids`, `corrections`, `provenance`.
     * Calculates append-only `Correction` records for modified fields (`old` $\rightarrow$ `new`).
2. **Task 5.2: Optimistic Concurrency Conflict Resolver (`apps/web/src/components/dialogs/ConflictModal.tsx`)**
   * If server returns HTTP 409 (`version_conflict`):
     * Open 3-way visual diff dialog: *Your edits* vs. *Server version*.
     * Allow reviewer to:
       1. Overwrite with current draft (force new version).
       2. Discard local edits and reload server version.
3. **Task 5.3: HITL Decision Actions & Graph Resume**
   * Action buttons on header toolbar:
     * **Approve:** Dispatches `POST /api/v1/runs/{id}/resume` with `action: 'approve'`.
     * **Save & Approve:** Saves new result version, then resumes run with `action: 'edit_and_approve'`.
     * **Rerun:** Prompts for optional model switch and resumes with `action: 'rerun'`.
     * **Reject:** Prompts for required comment and triggers `action: 'reject'`.

---

### 4. Milestone 4 Verification Gate: The Playwright End-to-End Test

Milestone 4 is declared complete when the following automated Playwright test suite passes cleanly:

```typescript
// apps/web/e2e/workspace.spec.ts
import { Buffer } from 'node:buffer'
import { test, expect } from '@playwright/test'

const MOCK_DOC_DETAIL = {
  record: {
    document_id: 'doc_test_statement',
    user_id: 'usr_admin_default',
    filename: 'synthetic_statement.pdf',
    size_bytes: 12345,
    sha256: 'abc123456789',
    status: 'needs_review',
    page_count: 2,
    uploaded_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
  },
  current_run: {
    run_id: 'run_test_1',
    status: 'waiting_human',
    triggered_by: 'system',
  },
  artifacts: [
    {
      artifact_id: 'art_pdf_1',
      document_id: 'doc_test_statement',
      kind: 'source_pdf',
      storage_uri: 'file:///mock.pdf',
      sha256: 'abc123456789',
      size_bytes: 12345,
      content_type: 'application/pdf',
      created_at: new Date().toISOString(),
    },
    {
      artifact_id: 'art_layout_1',
      document_id: 'doc_test_statement',
      kind: 'layout_index',
      storage_uri: 'file:///layout.json',
      sha256: 'def456',
      size_bytes: 5432,
      content_type: 'application/json',
      created_at: new Date().toISOString(),
    },
  ],
}

const MOCK_LAYOUT_SLICE = {
  artifact_id: 'art_layout_1',
  page: { page: 1, width: 612, height: 792, mediabox: [0, 0, 612, 792], cropbox: [0, 0, 612, 792] },
  words: [
    {
      id: 'p1w1',
      page: 1,
      text: '344.22',
      norm: '344.22',
      bbox: [250, 310, 300, 320],
      size: 8,
      line: 'p1L10',
      seg: 'p1L10s0',
      role: 'withdrawn',
    },
    {
      id: 'p1w2',
      page: 1,
      text: '2,620.34',
      norm: '2620.34',
      bbox: [240, 205, 300, 215],
      size: 8,
      line: 'p1L5',
      seg: 'p1L5s0',
      role: 'value',
    },
  ],
  lines: [],
  segments: [],
  tables: [],
  key_values: [],
}

const MOCK_RESULT = {
  result_id: 'res_test_1',
  document_id: 'doc_test_statement',
  run_id: 'run_test_1',
  version: 1,
  schema_version: '1.0',
  document_type: 'bank_statement',
  created_at: new Date().toISOString(),
  created_by: 'system',
  document_info: { issuer: 'Scotiabank', currency: 'CAD' },
  extraction: {
    institution: 'Scotiabank',
    opening_balance: '2620.34',
    transactions: [
      {
        date: '2023-04-24',
        description: 'MB-Transfer to Credit Card',
        withdrawal: '344.22',
        deposit: null,
        balance: '2276.12',
      },
      {
        date: '2023-04-28',
        description: 'Payroll dep.',
        withdrawal: null,
        deposit: '680.92',
        balance: '2957.04',
      },
    ],
  },
  validation: { checks: [] },
  field_meta: {
    // Both items below will now trigger review:
    '/transactions/0/withdrawal': { node_id: 'n_01', confidence: 0.60, review_state: 'pending' }, // <0.85 => low_confidence
    '/opening_balance': { node_id: 'n_02', confidence: 0.65, review_state: 'pending' },           // <0.85 => low_confidence
  },
  node_ids: {
    '/transactions/0/withdrawal': 'n_01',
    '/opening_balance': 'n_02',
  },
  provenance: {
    links: {
      '/transactions/0/withdrawal': {
        node_id: 'n_01',
        status: 'exact',
        spans: [{ page: 1, word_ids: ['p1w1'], rects: [[250, 310, 300, 320]] }],
      },
      '/opening_balance': {
        node_id: 'n_02',
        status: 'fuzzy',
        spans: [{ page: 1, word_ids: ['p1w2'], rects: [[240, 205, 300, 215]] }],
      },
    },
  },
  corrections: [],
}

test.describe('M4: Frontend Core Workspace Sync & Review', () => {
  test.beforeEach(async ({ page }) => {
    // Intercept backend API calls with deterministic fixtures
    await page.route('**/api/v1/documents/doc_test_statement', async (route) => {
      await route.fulfill({ status: 200, json: MOCK_DOC_DETAIL })
    })

    await page.route('**/api/v1/documents/doc_test_statement/result*', async (route) => {
      await route.fulfill({ status: 200, json: MOCK_RESULT })
    })

    await page.route('**/api/v1/artifacts/art_layout_1/layout?page=1', async (route) => {
      await route.fulfill({ status: 200, json: MOCK_LAYOUT_SLICE })
    })

    await page.route('**/api/v1/artifacts/art_pdf_1/file', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/pdf',
        body: Buffer.from('%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n3 0 obj<</Type/Page/MediaBox[0 0 612 792]>>endobj\nxref\n0 4\n0000000000 65535 f\n0000000010 00000 n\n0000000053 00000 n\n0000000102 00000 n\ntrailer<</Size 4/Root 1 0 R>>\nstartxref\n149\n%%EOF'),
      })
    })
  })

  test('bidirectional selection synchronization between PDF and Monaco JSON', async ({ page }) => {
    await page.goto('/documents/doc_test_statement')

    await expect(page.locator('.pdf-viewport')).toBeVisible()
    await expect(page.locator('.monaco-pane-container')).toBeVisible()
    await expect(page.locator('.review-sidebar')).toBeVisible()

    // 1. Click word "344.22" in PDF
    const wordHitbox = page.locator('[data-word-text="344.22"]')
    await expect(wordHitbox).toBeVisible()
    await wordHitbox.click()

    // Assert: Monaco editor decorates active line
    const activeLine = page.locator('.monaco-editor .selected-json-line')
    await expect(activeLine).toBeVisible()

    // 2. Select low-confidence "/opening_balance" item from Review Queue Sidebar
    const reviewCard = page.locator('.review-card').filter({ hasText: '/opening_balance' })
    await reviewCard.click()

    // Assert: SVG highlight on PDF pulses and becomes visible
    const pdfHighlight = page.locator('.highlight-layer rect[data-pointer="/opening_balance"]')
    await expect(pdfHighlight).toBeVisible()
    await expect(pdfHighlight).toHaveClass(/pulse/)
  })

  test('keyboard review triage shortcuts (J/K navigation and C confirm)', async ({ page }) => {
      await page.goto('/documents/doc_test_statement')
      await expect(page.locator('.review-sidebar')).toBeVisible()

      // Initially 2 items needing review
      await expect(page.locator('.pending-pill')).toContainText('2 pending')

      // Click sidebar container to guarantee keyboard focus
      await page.locator('.review-sidebar').click()

      // Navigate using 'J' key
      await page.keyboard.press('j')
      const selectedCard = page.locator('.review-card.selected')
      await expect(selectedCard).toBeVisible()

      // Confirm field using 'C' key
      await page.keyboard.press('c')

      // Assert: Card is confirmed and pending counter decrements to 1
      await expect(page.locator('.pending-pill')).toContainText('1 pending')
    })

  test('optimistic concurrency conflict handling (HTTP 409)', async ({ page }) => {
    // Intercept result endpoint specifically for this test:
    // GET returns MOCK_RESULT, POST returns 409 Conflict
    await page.route('**/api/v1/documents/doc_test_statement/result*', async (route) => {
      if (route.request().method() === 'POST') {
        await route.fulfill({
          status: 409,
          contentType: 'application/json',
          json: { detail: 'Version conflict. Document modified by another user.' },
        })
      } else {
        await route.fulfill({ status: 200, json: MOCK_RESULT })
      }
    })

    await page.goto('/documents/doc_test_statement')
    await expect(page.locator('.hitl-header-toolbar')).toBeVisible()

    // Click "Save Changes" on toolbar
    const saveButton = page.getByRole('button', { name: 'Save Changes' })
    await expect(saveButton).toBeVisible()
    await saveButton.click()

    // Assert: Conflict modal appears
    await expect(page.locator('.conflict-modal')).toBeVisible()
    await expect(page.getByText('Version Conflict Detected')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Reload Server Version' })).toBeVisible()
  })
})
```

---

### 5. Immediate Action Plan

To start Milestone 4 execution, proceed in this exact sequence:

| Step | Action | Deliverable |
| :--- | :--- | :--- |
| **1** | Build `PdfViewport.tsx` and Canvas highlight renderer | PDF viewer displaying document with word/line bounding boxes |
| **2** | Integrate Monaco JSON Editor with `jsonPointerMap.ts` | Code editor scrolling to JSON paths on selection bus updates |
| **3** | Implement `ReviewQueueSidebar.tsx` with jump-to-field | Triage sidebar displaying low-confidence / unlinked items |
| **4** | Connect `draftStore.ts` with `rekey.ts` and undo/redo | In-memory draft handling array mutations without link loss |
| **5** | Wire `SaveResult` and `resumeRun` API mutations | Complete review-to-approval workflow persisting to PostgreSQL |