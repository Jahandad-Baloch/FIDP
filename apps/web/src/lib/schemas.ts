// apps/web/schemas.ts
// Zod form schemas. Their output types must stay assignable 
// to the generated wire types (checked in schemas.test.ts).
import { z } from 'zod'
import type { UploadLimits } from './contracts'

const PROVIDERS = ['openai', 'anthropic', 'google', 'cohere', 'openai_compatible', 'openrouter'] as const
export const REASONING_EFFORTS = ['none', 'low', 'medium', 'high', 'xhigh', 'max'] as const
export const DOC_TYPE_CHOICES = ['auto', 'bank_statement', 'invoice'] as const
export const EVENT_TYPES = ['document.needs_review', 'document.approved', 'document.failed', 'export.ready'] as const
export type ReasoningEffort = typeof REASONING_EFFORTS[number]

export const isValidPointerPattern = (p: string) => /^(?:\/(?:[^/~*]|~[01])*|\/\*)+$/.test(p) && !p.includes('//')
const pointerPattern = z.string().refine(isValidPointerPattern, { message: 'Must look like /field or /items/*/field' })
const unit = z.number().min(0).max(1)

export const llmSelectionSchema = z.object({
  provider: z.enum(PROVIDERS),
  model: z.string().trim().min(1, 'Model name is required'),
  temperature: z.number().min(0).max(2).default(0.0),
  max_output_tokens: z.number().int().positive().nullable().optional(),
  base_url: z.string().url().nullable().optional(),
  credential_id: z.string().nullable().optional(),
  reasoning_effort: z.enum(REASONING_EFFORTS).nullable().optional(),
  thinking_budget: z.number().int().min(0).nullable().optional(),
}).superRefine((v, ctx) => {
  if (v.provider === 'openai_compatible' && !v.base_url)
    ctx.addIssue({ code: 'custom', path: ['base_url'], message: 'Base URL is required for OpenAI-compatible servers' })
})

export const hitlPolicySchema = z.object({
  confidence_threshold: unit.default(0.85),
  per_field_thresholds: z.record(pointerPattern, unit).default({}),
  always_review: z.array(pointerPattern).default([]),
  review_unlinked: z.boolean().default(true),
  review_ambiguous: z.boolean().default(true),
  review_fuzzy: z.boolean().default(false),
  review_failed_checks: z.boolean().default(true),
  auto_approve_when_clean: z.boolean().default(false),
})

export const uiPreferencesSchema = z.object({
  theme: z.enum(['system', 'light', 'dark']),
  density: z.enum(['comfortable', 'compact']),
  show_confidence_badges: z.boolean(),
  highlight_opacity: z.number().min(0.05).max(1),
})

export const privacyPolicySchema = z.object({
  mask_account_numbers: z.boolean().default(true),
  mask_account_holder: z.boolean().default(false),
  mask_last_name: z.boolean().default(false),
})

export const settingsFormSchema = z.object({
  user_id: z.string(),
  default_document_type: z.enum(DOC_TYPE_CHOICES),
  llm: llmSelectionSchema,
  hitl: hitlPolicySchema,
  privacy: privacyPolicySchema,
  ui: uiPreferencesSchema,
  updated_at: z.string().nullable(),
})

export const credentialFormSchema = z.object({
  provider: z.enum(PROVIDERS),
  label: z.string().trim().min(1).max(200),
  api_key: z.string().trim().min(8, 'That key looks too short'),
})

const urlOk = (u: string) => {
  try {
    const x = new URL(u)
    return x.protocol === 'https:' || (x.protocol === 'http:' && ['localhost', '127.0.0.1'].includes(x.hostname))
  } catch { return false }
}

export const webhookFormSchema = z.object({
  url: z.string().max(2048).refine(urlOk, { message: 'Must be https (http is allowed only for localhost)' }),
  description: z.string().max(500),
  events: z.array(z.enum(EVENT_TYPES)).nonempty('Pick at least one event')
    .refine(e => new Set(e).size === e.length, { message: 'Duplicate events' }),
})

export const exportFormSchema = z.object({
  format: z.enum(['json', 'csv', 'xlsx']),
  profile: z.enum(['clean', 'audit']).default('clean'),
  result_version: z.number().int().positive().nullable(),
  include_provenance: z.boolean(),
}).superRefine((v, ctx) => {
  if (v.include_provenance && v.format !== 'json')
    ctx.addIssue({ code: 'custom', path: ['include_provenance'], message: 'Provenance can only be embedded in JSON exports' })
  if (v.include_provenance && v.profile !== 'audit')
    ctx.addIssue({ code: 'custom', path: ['include_provenance'], message: 'Provenance is only available in Audit Archive profile' })
})

/** Upload form. Limits come from BootstrapResponse.upload_limits
 * the client never hard-codes them. */
export const makeUploadFormSchema = (limits: UploadLimits) => {
  const maxSize = limits.max_size_bytes ?? 25 * 1024 * 1024
  const maxBatch = limits.max_batch ?? 20
  const allowedMime = limits.allowed_mime_types ?? ['application/pdf']

  return z.object({
    files: z
      .array(
        z.object({
          name: z.string().min(1).max(500),
          size: z.number().int().positive().max(maxSize, 'File is too large'),
          type: z.string().refine(t => allowedMime.includes(t), { message: 'Only PDF files are accepted' }),
        })
      )
      .min(1, 'Choose at least one file')
      .max(maxBatch, `At most ${maxBatch} files per upload`),
    requested_type: z.enum(DOC_TYPE_CHOICES),
    priority: z.number().int().min(0),
  })
}
