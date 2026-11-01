// apps/web/e2e/invoice-processing.spec.ts
import { test, expect } from '@playwright/test'

test.describe('M6: Invoice Document Ingestion, Line-Item Review & Multi-Sheet Export', () => {
  test('operator processes invoice: upload -> line-item review -> export', async ({ page }) => {
    const mockDocId = 'doc_invoice_test_101'
    const mockRunId = 'run_invoice_test_101'
    const mockFilename = 'invoice_sample_acme.pdf'

    // Mock API Routes for deterministic execution in Playwright runner
    await page.route('**/api/health', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ status: 'ok', version: '0.1.0', database: true, queue_depth: 0 }),
      })
    })

    await page.route('**/api/v1/bootstrap', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          version: '0.1.0',
          user: { user_id: 'usr_admin', display_name: 'Admin', role: 'admin' },
          settings: {
            user_id: 'usr_admin',
            default_document_type: 'auto',
            llm: { provider: 'openai', model: 'gpt-4o-mini' },
            hitl: { confidence_threshold: 0.85, auto_approve_when_clean: false },
          },
          credentials: [],
          document_types: [
            {
              type: 'invoice',
              label: 'Invoice',
              schema_version: '1.0',
              json_schema: {},
              pipeline_id: 'invoice.default',
              field_labels: {
                '/vendor_name': 'Vendor name',
                '/invoice_number': 'Invoice number',
                '/subtotal': 'Subtotal',
                '/total': 'Total due',
                '/line_items/*/description': 'Line item description',
                '/line_items/*/amount': 'Line item amount',
              },
            },
          ],
          models: [],
          pipelines: [],
        }),
      })
    })

    let docStatus = 'queued'
    await page.route('**/api/v1/documents**', async (route) => {
      if (route.request().method() === 'POST' && !route.request().url().includes('/export')) {
        docStatus = 'needs_review'
        await route.fulfill({
          status: 201,
          contentType: 'application/json',
          body: JSON.stringify({
            document_id: mockDocId,
            user_id: 'usr_admin',
            filename: mockFilename,
            size_bytes: 12000,
            sha256: 'mock_sha',
            requested_type: 'invoice',
            detected_type: { type: 'invoice', confidence: 0.98 },
            status: 'needs_review',
            current_run_id: mockRunId,
            current_result_id: 'res_mock_1',
            current_result_version: 1,
            uploaded_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
          }),
        })
      } else {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            items: [
              {
                document_id: mockDocId,
                user_id: 'usr_admin',
                filename: mockFilename,
                size_bytes: 12000,
                sha256: 'mock_sha',
                requested_type: 'invoice',
                detected_type: { type: 'invoice', confidence: 0.98 },
                status: docStatus,
                current_run_id: mockRunId,
                current_result_id: 'res_mock_1',
                current_result_version: 1,
                review_summary: { pending: 2, low_confidence: 1, failed_checks: 0 },
                uploaded_at: new Date().toISOString(),
                updated_at: new Date().toISOString(),
              },
            ],
            total: 1,
          }),
        })
      }
    })

    await page.route(`**/api/v1/documents/${mockDocId}`, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          record: {
            document_id: mockDocId,
            user_id: 'usr_admin',
            filename: mockFilename,
            size_bytes: 12000,
            sha256: 'mock_sha',
            requested_type: 'invoice',
            status: 'needs_review',
            current_run_id: mockRunId,
            current_result_id: 'res_mock_1',
            current_result_version: 1,
            uploaded_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
          },
          current_run: { run_id: mockRunId, status: 'waiting_human', nodes: [] },
          current_result: { result_id: 'res_mock_1', version: 1, approval: { status: 'pending' } },
          artifacts: [
            { artifact_id: 'art_pdf_1', kind: 'source_pdf', document_id: mockDocId },
            { artifact_id: 'art_layout_1', kind: 'layout_index', document_id: mockDocId },
          ],
        }),
      })
    })

    const mockResult = {
      result_id: 'res_mock_1',
      document_id: mockDocId,
      run_id: mockRunId,
      version: 1,
      document_type: 'invoice',
      schema_version: '1.0',
      created_at: new Date().toISOString(),
      created_by: 'system',
      document_info: { issuer: 'Acme Corp', currency: 'USD' },
      extraction: {
        vendor_name: 'Acme Corp',
        invoice_number: 'INV-2026-001',
        subtotal: '250.00',
        total: '250.00',
        line_items: [
          { description: 'Cloud Services Hosting', quantity: '1', unit_price: '250.00', amount: '250.00' },
        ],
      },
      validation: { checks: [] },
      field_meta: {
        '/line_items/0/amount': { node_id: 'n_item_amt_1', confidence: 0.72, review_state: 'pending' },
        '/subtotal': { node_id: 'n_sub_1', confidence: 0.99, review_state: 'confirmed' },
      },
      node_ids: {
        '/line_items/0/amount': 'n_item_amt_1',
        '/subtotal': 'n_sub_1',
      },
      provenance: {
        links: {
          '/line_items/0/amount': {
            node_id: 'n_item_amt_1',
            status: 'fuzzy',
            confidence: 0.72,
            spans: [{ page: 1, word_ids: ['w_amt_1'], rects: [[450, 200, 500, 215]] }],
          },
        },
      },
    }

    await page.route(`**/api/v1/documents/${mockDocId}/result**`, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(mockResult),
      })
    })

    await page.route(`**/api/v1/artifacts/art_layout_1/layout**`, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          artifact_id: 'art_layout_1',
          page: { page: 1, width: 612, height: 792, mediabox: [0, 0, 612, 792], cropbox: [0, 0, 612, 792] },
          words: [{ id: 'w_amt_1', page: 1, text: '250.00', norm: '250.00', bbox: [450, 200, 500, 215], size: 10, line: 'l1', seg: 's1' }],
          lines: [],
          segments: [],
          tables: [],
          key_values: [],
        }),
      })
    })

    // Mock PDF file fetch
    await page.route('**/api/v1/artifacts/art_pdf_1/file', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/pdf',
        body: Buffer.from('%PDF-1.4\n%mock stream\n%%EOF'),
      })
    })

    // Mock Export creation and download
    await page.route(`**/api/v1/documents/${mockDocId}/export`, async (route) => {
      await route.fulfill({
        status: 201,
        contentType: 'application/json',
        body: JSON.stringify({
          export_id: 'exp_mock_123',
          document_id: mockDocId,
          result_id: 'res_mock_1',
          result_version: 1,
          format: 'xlsx',
          status: 'succeeded',
        }),
      })
    })

    await page.route('**/api/v1/exports/exp_mock_123/download', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        headers: { 'Content-Disposition': `attachment; filename="${mockFilename.replace('.pdf', '')}_v1.xlsx"` },
        body: Buffer.from('mock binary excel content'),
      })
    })

    // 1. Navigate to Queue view
    await page.goto('/queue')
    await expect(page.locator('.queue-container')).toBeVisible({ timeout: 10_000 })

    // Open upload modal
    await page.getByRole('button', { name: /Upload Documents/i }).click()
    await expect(page.locator('.upload-dialog')).toBeVisible()

    // Mock PDF file upload
    const fileChooserPromise = page.waitForEvent('filechooser')
    await page.locator('.dropzone-area').click()
    const fileChooser = await fileChooserPromise
    await fileChooser.setFiles({
      name: mockFilename,
      mimeType: 'application/pdf',
      buffer: Buffer.from('%PDF-1.4 mock content'),
    })

    // Confirm or select Invoice type
    const doctypeSelect = page.locator('#doctype-select')
    if (await doctypeSelect.isVisible()) {
      await doctypeSelect.selectOption('invoice')
    }

    // Start processing
    await page.getByRole('button', { name: /Start Processing/i }).click()

    // 2. Queue row appears with invoice type and transitions to needs_review
    const queueRow = page.locator('.queue-row').filter({ hasText: mockFilename })
    await expect(queueRow).toBeVisible({ timeout: 10_000 })
    await expect(queueRow.locator('.status-tag')).toContainText('needs_review', { timeout: 15_000 })

    // 3. Open Review Workspace
    await queueRow.click()
    await expect(page.locator('.pdf-viewport-container')).toBeVisible({ timeout: 15_000 })
    await expect(page.locator('.monaco-pane-container')).toBeVisible({ timeout: 15_000 })
    await expect(page.locator('.review-sidebar-container')).toBeVisible()

    // 4. Line item review card in sidebar
    const lineItemCard = page.locator('.review-card').filter({ hasText: /line_items/i }).first()
    await expect(lineItemCard).toBeVisible()
    await lineItemCard.click()

    // Monaco highlights the line
    await expect(page.locator('.selected-json-line')).toBeVisible()

    // Keyboard shortcut 'c' confirms value
    await page.keyboard.press('c')

    // 5. Trigger Multi-Sheet Export
    const exportButton = page.getByRole('button', { name: /Export/i })
    await expect(exportButton).toBeVisible()
    await exportButton.click()

    // Export Modal verification
    const exportModal = page.locator('.export-modal')
    await expect(exportModal).toBeVisible()

    // Select Excel (.xlsx) format
    await exportModal.getByRole('button', { name: /Excel/i }).click()

    // Intercept download event
    const downloadPromise = page.waitForEvent('download')
    await exportModal.getByRole('button', { name: /Download File/i }).click()
    const download = await downloadPromise

    // Verify filename format
    expect(download.suggestedFilename()).toContain('.xlsx')
    expect(download.suggestedFilename()).toContain('invoice_sample_acme')
  })
})