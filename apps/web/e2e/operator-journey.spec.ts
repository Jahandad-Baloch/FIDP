// apps/web/e2e/operator-journey.spec.ts

import { Buffer } from 'node:buffer'
import { test, expect } from '@playwright/test'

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
  config: {
    document_type: 'bank_statement',
    schema_version: '1.0',
    pipeline_id: 'bank_statement.default',
    llm: { provider: 'openai', model: 'gpt-4o-mini' },
    hitl: { confidence_threshold: 0.85 },
  },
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

    await page.route('**/api/health', async (route) => {
      await route.fulfill({ status: 200, json: { status: 'ok', version: '0.1.0', database: true, queue_depth: 0 } })
    })

    // Mock document detail endpoint for graph view resolution
    await page.route('**/api/v1/documents/doc_test_statement', async (route) => {
      await route.fulfill({
        status: 200,
        json: {
          record: {
            document_id: 'doc_test_statement',
            user_id: 'usr_admin_default',
            filename: 'statement_batch_01.pdf',
            size_bytes: 4096,
            sha256: 'abc987654321',
            status: 'needs_review',
            current_run_id: 'run_test_statement',
            uploaded_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
          },
          current_run: {
            run_id: 'run_test_statement',
            status: 'waiting_human',
          },
          artifacts: [],
        },
      })
    })

    // Mock document runs lineage query
    await page.route('**/api/v1/documents/doc_test_statement/runs', async (route) => {
      await route.fulfill({ status: 200, json: [MOCK_RUN] })
    })

    // Document collection intake & list endpoint (strictly scoped to /api/v1/documents with optional query string)
    await page.route(/\/api\/v1\/documents(\?.*)?$/, async (route) => {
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
            current_run_id: 'run_test_statement',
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
                current_run_id: 'run_test_statement',
                uploaded_at: new Date().toISOString(),
                updated_at: new Date().toISOString(),
              },
            ]
          : []
        await route.fulfill({ status: 200, json: { items, total: items.length } })
      }
    })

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

    await page.route(/\/api\/v1\/settings(\?.*)?$/, async (route) => {
      await route.fulfill({ status: 200, json: MOCK_BOOTSTRAP.settings })
    })

    await page.route('**/api/v1/bootstrap', async (route) => {
      await route.fulfill({
        status: 200,
        json: {
          ...MOCK_BOOTSTRAP,
          credentials,
        },
      })
    })

    await page.route('**/api/v1/runs/**', async (route) => {
      await route.fulfill({ status: 200, json: MOCK_RUN })
    })
  })

  test('full operator journey: upload -> queue monitoring -> settings -> graph visualization', async ({ page }) => {
    await page.goto('/queue')
    await expect(page.locator('.queue-table')).toBeVisible()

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

    const queueRow = page.locator('.queue-row').filter({ hasText: 'statement_batch_01.pdf' })
    await expect(queueRow).toBeVisible()
    await expect(queueRow.locator('.chip.st-queued')).toContainText(/queued/i)

    await expect(queueRow.locator('.chip.st-needs_review')).toContainText(/needs review/i, { timeout: 15_000 })
    await page.getByRole('button', { name: 'Settings' }).click()
    await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible()

    // Switch to Credentials Vault tab if tabs are present
    const credsTab = page.getByRole('button', { name: /Credentials Vault/i })
    if (await credsTab.isVisible()) {
      await credsTab.click()
    }

    await page.getByRole('button', { name: 'Add Credential' }).click()
    await page.getByLabel('Label').fill('Production OpenAI')
    await page.getByLabel('API Key').fill('sk-proj-testkey1234567890abcdef')
    await page.getByRole('button', { name: 'Save Key' }).click()

    await expect(page.locator('.credential-row')).toContainText('cdef')

    await page.goto('/documents/doc_test_statement/graph')
    await expect(page.locator('.react-flow')).toBeVisible()

    await expect(page.locator('.react-flow__node').filter({ hasText: 'Ingest PDF' })).toBeVisible()
    await expect(page.locator('.react-flow__node').filter({ hasText: 'Human review' })).toBeVisible()

    const hitlNode = page.locator('.react-flow__node').filter({ hasText: 'Human review' })
    await expect(hitlNode.locator('.status-badge')).toContainText('waiting_human')
  })

  test('deep link navigation with target JSON pointer', async ({ page }) => {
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

    await page.goto('/documents/doc_deep_link?pointer=/transactions/0/withdrawal')
    await expect(page.locator('.monaco-editor')).toBeVisible()

    // Assert: Monaco highlights the selected target line (use .first() to avoid strict mode violations on Monaco overlay elements)
    await expect(page.locator('.monaco-editor .selected-json-line').first()).toBeVisible()
  })
})