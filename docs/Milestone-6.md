# Milestone 6: Invoice Document Type Plugin & Multi-Type Evaluation

### 1. Strategic Context & Current Position

**Milestones 1 through 5** are complete and verified:
* **M1 (Contracts & Scaffolding):** The 4-container production stack (`postgres:17-alpine`, `fidp_api`, `fidp_worker`, `fidp_web`) boots cleanly, with automated contract drift prevention (`scripts/export_json_schema.py` $\leftrightarrow$ `json2ts` $\leftrightarrow$ `contracts.d.ts`).
* **M2 (Geometry & Alignment):** Deterministic PDF text layout extraction, monotone sequence alignment, scalar bounding-box hit testing, and provenance mapping achieve $\ge 95\%$ coverage on financial layouts.
* **M3 (Backend Pipeline):** Asynchronous document processing via PostgreSQL `SKIP LOCKED` worker queues, resilient LLM structured extraction with automatic repair loops, arithmetic validation checks, and HITL gate interrupts.
* **M4 (Frontend Core Workspace):** Synchronized split-pane review (`PdfViewport` $\leftrightarrow$ `MonacoJsonEditor` $\leftrightarrow$ `ReviewQueueSidebar` $\leftrightarrow$ `HitlToolbar`), candidate cycling, word hit-testing, and HTTP 409 optimistic concurrency resolution.
* **M5 (Queue, Settings & Pipeline Graph):** Full operator triage journey (`/queue`), encrypted provider credential vault, per-field review policies (`/settings`), real-time SSE stream reconnection, and topological DAG visualization (`/documents/:id/graph`).

The system is now ready for **Milestone 6: Invoice Document Type Plugin & Multi-Type Evaluation**.

```
                   MILESTONE 6: MULTI-TYPE PLUGIN SYSTEM & EVALUATION FLOW
                   
       Digital / Scanned Invoice PDFs                      Synthetic Ground Truth
      (amazon_invoice_fr, pdf-invoice-sample,            (Evaluation Cases & Datasets)
       00009.png, 00011.jpg, tax invoice 2)                          │
                         │                                           │
                         ▼                                           │
        ┌──────────────────────────────────┐                         │
        │    Layout & Geometry Adapter     │                         │
        │ • Line-item table detection      │                         │
        │ • Multi-column numeric anchor    │                         │
        │ • Header/summary label-values    │                         │
        └────────────────┬─────────────────┘                         │
                         │                                           │
                         ▼                                           │
        ┌──────────────────────────────────┐                         │
        │      Invoice Plugin Engine       │                         │
        │ • Extraction: InvoiceExtraction  │                         │
        │ • Alignment: INVOICE_PROFILE     │                         │
        │ • Validation: validate_invoice   │                         │
        │ • Export: Multi-sheet CSV/XLSX   │                         │
        └────────────────┬─────────────────┘                         │
                         │                                           │
            ┌────────────┴────────────┐                              │
            ▼                         ▼                              ▼
 ┌─────────────────────┐   ┌─────────────────────┐       ┌───────────────────────┐
 │   Review Workspace  │   │  Backend Reporting  │       │  fidp_eval Benchmark  │
 │ • Line-item rows    │   │ • Line item math    │ <───> │ • Precision & Recall  │
 │ • Tax/Subtotal sync │   │ • Due date sequence │       │ • Mean IoU over rects │
 │ • Array re-keying   │   │ • Export generation │       │ • Markdown scorecard  │
 └─────────────────────┘   └─────────────────────┘       └───────────────────────┘
```

**M6 Exit Criterion:**  
A two-fold automated verification gate passes completely:
1. **End-to-End Ingestion & Triage:** An invoice fixture (`packages/contracts/fixtures/public/invoices/digital/pdf-invoice-sample.pdf`) is processed through the pipeline, auto-classifies as `invoice`, extracts scalar totals and tabular `line_items`, links with $\ge 90\%$ provenance precision, and reconciles line-item math and date chronology.
2. **Evaluation Harness Benchmark:** Running `uv run python -m fidp_eval` against an invoice benchmark dataset achieves $\ge 90\%$ link precision, $\ge 85\%$ recall, and generates a field-type Markdown evaluation scorecard without modifying the core framework architecture.

---

### 2. Architectural Guardrails for Milestone 6

To satisfy the plugin architecture mandated by the PRD, enforce these structural rules:

1. **Zero Core Architectural Modifications:**  
   The core pipeline DAG (`fidp_api/pipeline/runner.py`, `nodes.py`) and alignment engine (`fidp_core/aligner/engine.py`) **must not** contain document-type hardcoding. All document-specific logic must be dispatched polymorphically through `fidp_core/doctypes/` registry lookups.
2. **Bidirectional Line-Item Table Alignment:**  
   The geometry adapter must generalize beyond bank statement transaction formats to extract table columns for line items (`description`, `quantity`, `unit_price`, `amount`) even when explicit table grid borders are missing.
3. **Array Mutation Invariance:**  
   When invoice line items are added, deleted, or reordered during human review in `MonacoJsonEditor`, array re-keying (`remapRecord`, `remapPointers` in `apps/web/src/lib/rekey.ts`) must update field metadata and provenance maps without corrupting pointer offsets.
4. **Strict Multi-Sheet Export Mapping:**  
   Invoice exports must follow `DEFAULT_EXPORT_MAPPINGS[DocumentType.INVOICE]`, writing scalar header fields (`vendor_name`, `invoice_number`, `invoice_date`, `total`) to a "Summary" sheet and repeating rows (`description`, `quantity`, `unit_price`, `amount`) to a "Line items" sheet.

---

### 3. Milestone 6 Concrete Execution Plan

#### Work Package 1: Generalized Geometry Engine for Line-Item Tables
*Objective: Upgrade geometry extraction and layout adapter to reliably detect invoice tables and line items across digital and scanned PDF layouts.*

1. **Task 1.1: Multi-Column Geometry Clustering (`packages/core/src/fidp_core/geometry/geometry_index.py`)**
   * Enhance `Params` to support invoice column header keywords: `description`, `qty`, `quantity`, `unit price`, `price`, `rate`, `amount`, `total`.
   * Adapt line clustering to group multi-line item descriptions that span multiple lines before numeric amount columns.
   * Preserve non-table key-value summary blocks for vendor information, tax numbers, and invoice summary blocks (`Subtotal`, `Tax`, `Total Due`).
2. **Task 1.2: Line-Item Layout Adapter (`packages/core/src/fidp_core/geometry/layout_adapter.py`)**
   * Update `layout_from_geometry_dict` to accept arbitrary `table_kind` (supporting `"line_items"` alongside `"transactions"`).
   * Emit `TableRow` instances with kind `"line_item"`, anchoring word IDs and bounding boxes for `description`, `quantity`, `unit_price`, and `amount` cells.
3. **Task 1.3: Digital and Scanned Invoice Fixture Tests (`packages/core/tests/test_geometry_invoice.py`)**
   * Create test fixtures verifying line-item extraction across public invoice samples (`amazon_invoice_fr.pdf`, `pdf-invoice-sample.pdf`).
   * Verify word region classifications (`table`, `label`, `value`, `furniture`) for invoice layouts.

---

#### Work Package 2: Complete Invoice Plugin & Prompt Engineering
*Objective: Build out extraction prompt templates, structured output repair rules, and profile configurations for the invoice document type.*

1. **Task 2.1: Invoice Alignment Profile (`packages/core/src/fidp_core/doctypes/invoice.py`)**
   * Finalize `INVOICE_PROFILE` with `ArrayBinding` for `/line_items` and scalar bindings for:
     * `/vendor_name` (free text)
     * `/invoice_number` (id regex patterns: `invoice\s*#?`, `inv\s*no`)
     * `/invoice_date` and `/due_date` (dates with format inference)
     * `/subtotal`, `/tax_total`, `/total` (monetary amounts with currency symbol stripping)
2. **Task 2.2: LLM Few-Shot Evidence Extraction Prompting (`apps/api/src/fidp_api/pipeline/nodes.py`)**
   * Implement invoice-specific system prompt guidelines requesting line evidence pointers for invoice metadata and table rows.
   * Support multi-currency extraction (`CAD`, `USD`, `EUR`, `GBP`) defaulting to canonical ISO codes.
3. **Task 2.3: Schema Validation & Arithmetic Sanity Checks (`packages/core/src/fidp_core/validation/invoice.py`)**
   * Verify arithmetic reconciliation:
     * `invoice_totals`: $\sum(\text{line\_items.amount}) = \text{subtotal}$ and $\text{subtotal} + \text{tax\_total} = \text{total}$.
     * `line_item_math`: $\text{quantity} \times \text{unit\_price} = \text{amount}$ (with $\pm 0.01$ rounding tolerance).
     * `invoice_dates`: $\text{due\_date} \ge \text{invoice\_date}$.
   * Verify check result mapping into `ValidationReport` with affected JSON pointers.

---

#### Work Package 3: Multi-Sheet Export Generation (CSV & XLSX)
*Objective: Implement the document export service generating structured tabular downloads from approved extractions.*

1. **Task 3.1: Export Execution Engine (`apps/api/src/fidp_api/pipeline/export.py`)**
   * Implement tabular serialization mapping `ExtractionResult` fields into CSV and Excel (`openpyxl`) workbooks using `ExportColumnMapping`.
   * For invoices:
     * Sheet 1: `Summary` containing vendor, invoice number, dates, and grand totals.
     * Sheet 2: `Line items` containing individual extracted line items with formatted decimals and unit prices.
2. **Task 3.2: Export Artifact Generation & Download Router (`apps/api/src/fidp_api/routers/exports.py`)**
   * Implement `POST /api/v1/documents/{id}/export` accepting `ExportRequest`.
   * Create export job in `JobRepository`, run export worker task, and persist file artifact in `LocalStorage`.
   * Implement `GET /api/v1/exports/{export_id}/download` streaming the generated file.

---

#### Work Package 4: Frontend Invoice Workspace & Line-Item Review Extensions
*Objective: Adapt the review interface to display invoice line-item tables, validation badges, and multi-sheet export actions.*

1. **Task 4.1: Dynamic Document Type Workspace Adaptation (`apps/web/src/components/review/ReviewQueueSidebar.tsx`)**
   * Ensure review cards, reason chips, and candidate pickers adapt labels based on `DocumentTypeDescriptor.field_labels` (e.g., displaying "Line item" instead of "Transaction").
   * Surface invoice-specific validation failures (`invoice_totals`, `line_item_math`) with direct link-to-field navigation.
2. **Task 4.2: Export Modal Dialog (`apps/web/src/components/dialogs/ExportModal.tsx`)**
   * Provide format selection: JSON (with optional provenance rects), CSV, and Excel (XLSX).
   * Allow version targeting (current vs historical version).
   * Display export download progress and trigger browser file downloads.
3. **Task 4.3: Monaco Line-Item Structural Completion**
   * Verify array insertion and deletion shortcuts for `/line_items/*` in `MonacoJsonEditor.tsx` preserve node identity and provenance integrity.

---

#### Work Package 5: Evaluation Harness Benchmark for Multi-Document Types
*Objective: Build synthetic invoice generators and benchmark runner measuring link precision, recall, and IoU over invoice datasets.*

1. **Task 5.1: Synthetic Invoice Generator (`eval/src/fidp_eval/synthetic/invoice.py`)**
   * Create a ReportLab-based synthetic invoice generator mimicking realistic commercial invoices:
     * Single and multi-page invoices.
     * Variable line-item counts (5 to 50 items) with wrapped item descriptions.
     * Variable tax structures (GST/PST, VAT, zero-rated).
     * Ground truth generation for all scalar fields and bounding-box coordinates for each line-item cell.
2. **Task 5.2: Multi-Type Evaluation Benchmark (`eval/src/fidp_eval/runner.py`)**
   * Extend `run_case` to support dataset specifications targeting `invoice` alongside `bank_statement`.
   * Benchmark aligner performance with ground-truth extraction vs LLM extraction.
   * Output aggregate scorecard in Markdown displaying precision, recall, and mean IoU per field type (`amount`, `date`, `text`, `id`).

---

### 4. Milestone 6 Verification Gate: Playwright & Evaluation Test Plan

Milestone 6 is declared complete when the following verification gates pass cleanly:

#### Verification Gate A: Playwright End-to-End Invoice Processing Test
```typescript
// apps/web/e2e/invoice-processing.spec.ts
import { test, expect } from '@playwright/test'

test.describe('M6: Invoice Document Ingestion & Line-Item Review', () => {
  test('operator processes invoice: upload -> auto-classify -> line-item review -> export', async ({ page }) => {
    // 1. Navigate to Queue page and upload invoice sample
    await page.goto('/queue')
    await expect(page.locator('.queue-table')).toBeVisible()

    await page.getByRole('button', { name: 'Upload Documents' }).click()
    const fileChooserPromise = page.waitForEvent('filechooser')
    await page.locator('.dropzone-area').click()
    const fileChooser = await fileChooserPromise
    await fileChooser.setFiles({
      name: 'invoice_sample_acme.pdf',
      mimeType: 'application/pdf',
      buffer: Buffer.from('%PDF-1.4 mock invoice content'),
    })
    
    // Select Auto or Invoice
    await page.locator('#doctype-select').selectOption('invoice')
    await page.getByRole('button', { name: 'Start Processing' }).click()

    // 2. Document appears with invoice badge and transitions to needs_review
    const queueRow = page.locator('.queue-row').filter({ hasText: 'invoice_sample_acme.pdf' })
    await expect(queueRow).toBeVisible()
    await expect(queueRow.locator('.type-badge')).toContainText('invoice')
    await expect(queueRow.locator('.status-tag')).toContainText('needs_review', { timeout: 15_000 })

    // 3. Open Review Workspace
    await queueRow.click()
    await expect(page.locator('.pdf-viewport')).toBeVisible()
    await expect(page.locator('.monaco-editor')).toBeVisible()

    // 4. Line-item review cards appear in sidebar
    const lineItemCard = page.locator('.review-card').filter({ hasText: '/line_items/0/amount' })
    await expect(lineItemCard).toBeVisible()
    await lineItemCard.click()

    // Assert: Monaco highlights corresponding line item and PDF highlights amount cell
    await expect(page.locator('.monaco-editor .selected-json-line')).toBeVisible()
    await expect(page.locator('.highlight-layer rect[data-pointer="/line_items/0/amount"]')).toBeVisible()

    // Confirm line-item via keyboard shortcut 'C'
    await page.keyboard.press('c')
    await expect(lineItemCard.locator('.reason-badge')).not.toBeVisible()

    // 5. Trigger Multi-Sheet Export
    await page.getByRole('button', { name: 'Export' }).click()
    await expect(page.locator('.export-modal')).toBeVisible()
    await page.locator('select[name="format"]').selectOption('xlsx')
    
    const downloadPromise = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Download File' }).click()
    const download = await downloadPromise
    expect(download.suggestedFilename()).toContain('.xlsx')
  })
})
```

#### Verification Gate B: Evaluation Harness Benchmark Gate
Run the evaluation harness over synthetic invoice datasets:
```bash
uv run python -m fidp_eval eval/datasets/synthetic_invoices.json --iou 0.5 --out eval/reports/m6_invoice_benchmark.md
```

**Passing Thresholds:**
* Overall Link Precision: $\ge 90.0\%$
* Overall Link Recall: $\ge 85.0\%$
* Table Line-Item Match Rate: $\ge 92.0\%$
* Mean IoU on Matched Cells: $\ge 0.70$
* Zero Regression on Bank Statement Benchmark ($\ge 95.0\%$ precision)

---

### 5. Immediate Action Plan

To start Milestone 6 execution, proceed in this exact sequence:

| Step | Action | Deliverable |
| :--- | :--- | :--- |
| **1** | Generalize `geometry_index.py` & `layout_adapter.py` for Line-Item Tables | Multi-column table geometry support for invoice headers and tabular items |
| **2** | Finalize `INVOICE_PROFILE` & Validation Rules in `fidp_core/doctypes/invoice.py` | Complete invoice alignment bindings, arithmetic checks, and column definitions |
| **3** | Build Export Service (`openpyxl`/CSV) & Router in `fidp_api` | Multi-sheet Excel and CSV downloads respecting invoice export column mappings |
| **4** | Build Synthetic Invoice Generator & Evaluation Harness Dataset in `fidp_eval` | Automated evaluation benchmark producing standardized precision/recall scorecards |
| **5** | Integrate Export Modal in Frontend & Verify M6 Verification Gates | Automated Playwright test and benchmark scorecard confirming M6 completion |