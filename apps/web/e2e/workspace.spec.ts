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
    '/transactions/0/withdrawal': { node_id: 'n_01', confidence: 0.60, review_state: 'pending' },
    '/opening_balance': { node_id: 'n_02', confidence: 0.65, review_state: 'pending' },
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
    await page.route('**/api/health', async (route) => {
      await route.fulfill({
        status: 200,
        json: { status: 'ok', version: '0.1.0', database: true, queue_depth: 0 },
      })
    })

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

    await page.route('**/api/v1/bootstrap', async (route) => {
      await route.fulfill({
        status: 200,
        json: {
          version: '0.1.0',
          user: { user_id: 'usr_admin_default', display_name: 'Admin', role: 'admin' },
          settings: {
            user_id: 'usr_admin_default',
            default_document_type: 'auto',
            llm: { provider: 'openai', model: 'gpt-4o-mini', temperature: 0.0 },
            hitl: { confidence_threshold: 0.85, auto_approve_when_clean: false },
          },
          credentials: [],
          document_types: [],
          models: [],
          pipelines: [],
          features: { auth_mode: 'local', sovereign_mode: false },
        },
      })
    })
  })

  test('bidirectional selection synchronization between PDF and Monaco JSON', async ({ page }) => {
    await page.goto('/documents/doc_test_statement')

    await expect(page.locator('.pdf-viewport')).toBeVisible()
    await expect(page.locator('.monaco-pane-container')).toBeVisible()
    await expect(page.locator('.rq')).toBeVisible()

    // 1. Click word "344.22" in PDF
    const wordHitbox = page.locator('[data-word-text="344.22"]')
    await expect(wordHitbox).toBeVisible()
    await wordHitbox.click()

    // Assert: Monaco editor decorates active line
    const activeLine = page.locator('.monaco-editor .selected-json-line').first()
    await expect(activeLine).toBeVisible()

    // 2. Select low-confidence "/opening_balance" item from Review Queue Sidebar
    const reviewCard = page.locator('.rq-card').filter({ hasText: '/opening_balance' })
    await reviewCard.click()

    // Assert: SVG highlight on PDF pulses and becomes visible
    const pdfHighlight = page.locator('.highlight-layer rect[data-pointer="/opening_balance"]')
    await expect(pdfHighlight).toBeVisible()
    await expect(pdfHighlight).toHaveClass(/pulse/)
  })

  test('keyboard review triage shortcuts (J/K navigation and C confirm)', async ({ page }) => {
    await page.goto('/documents/doc_test_statement')
    await expect(page.locator('.rq')).toBeVisible()

    await expect(page.locator('.pending-pill')).toContainText('2 pending')

    await page.locator('.rq').click()

    await page.keyboard.press('j')
    const selectedCard = page.locator('.rq-card.sel')
    await expect(selectedCard).toBeVisible()

    await page.keyboard.press('c')

    await expect(page.locator('.pending-pill')).toContainText('1 pending')
  })

  test('optimistic concurrency conflict handling (HTTP 409)', async ({ page }) => {
    let postHit = false
    await page.route('**/api/v1/documents/doc_test_statement/result*', async (route) => {
      if (route.request().method() === 'POST') {
        postHit = true
        await route.fulfill({
          status: 409,
          contentType: 'application/json',
          json: {
            detail: {
              code: 'version_conflict',
              message: 'Version conflict. Document modified by another user.',
              server_version: 2,
            },
          },
        })
      } else {
        await route.fulfill({
          status: 200,
          json: postHit ? { ...MOCK_RESULT, version: 2 } : MOCK_RESULT,
        })
      }
    })

    await page.goto('/documents/doc_test_statement')
    await expect(page.locator('.docbar')).toBeVisible()
    await expect(page.locator('.rq')).toBeVisible()

    // Confirm one field so the draft becomes dirty and "Save draft" is enabled
    await page.locator('.rq').click()
    await page.keyboard.press('j')
    await page.keyboard.press('c')

    const saveButton = page.getByRole('button', { name: /Save draft/i })
    await expect(saveButton).toBeEnabled()
    await saveButton.click()

    await expect(page.locator('.conflict-modal')).toBeVisible()
    await expect(page.getByText('Version Conflict Detected')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Reload Server Version' })).toBeVisible()
  })
})