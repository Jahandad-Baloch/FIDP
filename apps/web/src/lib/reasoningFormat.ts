// apps/web/src/lib/reasoningFormat.ts

/**
 * Heuristic formatter for free-form model chain-of-thought traces.
 * Recognizes the ledger-style structure reasoning models emit for financial
 * documents (page markers, "- Mon D | type | amount | balance - prev ± amt = bal ✓ KIND - merchant"
 * check lines, totals reconciliation chains) and degrades gracefully to
 * readable prose for anything it does not recognize.
 */

export interface TxnCheck {
  date: string
  label: string
  merchant: string
  amount: string
  balance: string
  equation: string | null
  passed: boolean | null
  kind: 'WITHDRAWAL' | 'DEPOSIT' | null
}

export interface TotalChain {
  label: string
  expression: string | null
  steps: string[]
  matched: boolean | null
  value: string | null
}

export type TraceBlock =
  | { type: 'prose'; paragraphs: string[] }
  | { type: 'bullets'; items: string[] }
  | { type: 'txns'; rows: TxnCheck[]; notes: string[] }
  | { type: 'totals'; chains: TotalChain[] }

export interface TraceSection {
  id: string
  title: string
  icon: 'overview' | 'page' | 'totals' | 'output'
  blocks: TraceBlock[]
  checkCount: number
  passCount: number
}

const TXN_LINE =
  /^-\s*([A-Za-z]{3,9}\s+\d{1,2})\s*\|\s*([^|]+?)\s*\|\s*\$?([\d,]+(?:\.\d{1,2})?)\s*\|\s*\$?([\d,]+(?:\.\d{1,2})?)\s*(?:-\s*([\d,]+(?:\.\d{1,2})?)\s*([+\-])\s*([\d,]+(?:\.\d{1,2})?)\s*=\s*([\d,]+(?:\.\d{1,2})?))?\s*(✓|✗)?\s*(WITHDRAWAL|DEPOSIT)?\s*(?:-\s*(.*))?$/

function reflow(raw: string): string {
  let text = raw.replace(/\r/g, '')
  text = text.replace(/\s*(Page\s+\d+\s*:)/gi, '\n\n$1\n')
  text = text.replace(/\s*(Let me verify the totals?\s*:)/gi, '\n\n$1\n')
  text = text.replace(/\s*(Now let me build the JSON|The schema is|Let me construct a reasonable schema|Fields:)/gi, '\n\n$1')
  text = text.replace(/\s+-\s+(?=[A-Za-z]{3,9}\s+\d{1,2}\s*\|)/g, '\n- ')
  text = text.replace(/\s+-\s+(?=(?:Opening|Closing|Minus|Plus)\b)/g, '\n- ')
  text = text.replace(/\s+-\s+(?=[a-z][a-z_]*\s*[(:])/g, '\n- ')
  return text
}

function toParagraphs(text: string): string[] {
  const trimmed = text.trim()
  if (!trimmed) return []
  const sentences = trimmed.split(/(?<=[.:;])\s+(?=[A-Z0-9$])/)
  const paragraphs: string[] = []
  for (let i = 0; i < sentences.length; i += 3) {
    paragraphs.push(sentences.slice(i, i + 3).join(' '))
  }
  return paragraphs
}

function parseTxnLine(line: string): TxnCheck | null {
  const m = line.match(TXN_LINE)
  if (!m) return null
  return {
    date: m[1]!,
    label: m[2]!.trim(),
    amount: m[3]!,
    balance: m[4]!,
    equation: m[5] ? `${m[5]} ${m[6]} ${m[7]} = ${m[8]}` : null,
    passed: m[9] === '✓' ? true : m[9] === '✗' ? false : null,
    kind: (m[10] as 'WITHDRAWAL' | 'DEPOSIT' | undefined) ?? null,
    merchant: (m[11] ?? '').trim(),
  }
}

function parseTotals(joined: string): TotalChain[] {
  const chains: TotalChain[] = []
  for (const label of ['Withdrawals', 'Deposits']) {
    const startRe = new RegExp(`(?:^|\\s)${label}:\\s*`, 'i')
    const startMatch = startRe.exec(joined)
    if (!startMatch) continue
    const start = startMatch.index + startMatch[0].length
    const rest = joined.slice(start)
    const endMatch = /(?:Let me add|Deposits\s*:|Withdrawals\s*:|Everything checks out|$)/i.exec(rest)
    const expression = rest.slice(0, endMatch ? endMatch.index : rest.length).trim() || null

    const addIdx = rest.search(/Let me add\s*:/i)
    let stepsSource = rest
    if (addIdx >= 0) {
      const afterAdd = rest.slice(addIdx)
      const stop = /(?:Deposits\s*:|Everything checks out)/i.exec(afterAdd)
      stepsSource = stop ? afterAdd.slice(0, stop.index) : afterAdd
    }
    const steps = [...stepsSource.matchAll(/([\d,]+(?:\.\d{1,2})?)\s*\+\s*([\d,]+(?:\.\d{1,2})?)\s*=\s*([\d,]+(?:\.\d{1,2})?)/g)]
      .map((s) => `${s[1]} + ${s[2]} = ${s[3]}`)

    const matchRe = new RegExp(`(✓|✗)\\s*Matches total ${label}\\s*\\$?([\\d,]+(?:\\.\\d{1,2})?)`, 'i')
    const matched = matchRe.exec(joined)
    chains.push({
      label,
      expression,
      steps,
      matched: matched ? matched[1] === '✓' : null,
      value: matched?.[2] ?? (steps.length ? steps[steps.length - 1]!.split('= ')[1]! : null),
    })
  }
  return chains
}

export function parseReasoning(raw: string): TraceSection[] {
  if (!raw || !raw.trim()) return []
  const lines = reflow(raw).split(/\n+/).map((l) => l.trim()).filter(Boolean)

  interface Bucket { title: string; icon: TraceSection['icon']; lines: string[] }
  const buckets: Bucket[] = [{ title: 'Overview', icon: 'overview', lines: [] }]

  for (const line of lines) {
    const page = line.match(/^Page\s+(\d+)\s*:/i)
    if (page) {
      buckets.push({ title: `Page ${page[1]} — Transaction Checks`, icon: 'page', lines: [] })
    } else if (/^Let me verify the totals?/i.test(line)) {
      buckets.push({ title: 'Totals Reconciliation', icon: 'totals', lines: [line] })
    } else if (/^(Now let me build the JSON|The schema is|Let me construct a reasonable schema|Fields:)/i.test(line)
      && buckets[buckets.length - 1]!.icon !== 'output') {
      buckets.push({ title: 'Output Construction', icon: 'output', lines: [line] })
    } else {
      buckets[buckets.length - 1]!.lines.push(line)
    }
  }

  const sections: TraceSection[] = []
  buckets.forEach((bucket, idx) => {
    if (bucket.lines.length === 0 && idx > 0) return
    const blocks: TraceBlock[] = []
    let checkCount = 0
    let passCount = 0

    if (bucket.icon === 'page') {
      const rows: TxnCheck[] = []
      const notes: string[] = []
      const proseLines: string[] = []
      for (const line of bucket.lines) {
        if (line.startsWith('- ')) {
          const txn = parseTxnLine(line)
          if (txn) { rows.push(txn); continue }
          if (/NOT a transaction|Closing Balance|Opening Balance/i.test(line)) { notes.push(line.slice(2)); continue }
          proseLines.push(line.slice(2))
        } else {
          proseLines.push(line)
        }
      }
      const paragraphs = toParagraphs(proseLines.join(' '))
      if (paragraphs.length) blocks.push({ type: 'prose', paragraphs })
      if (rows.length || notes.length) blocks.push({ type: 'txns', rows, notes })
      checkCount = rows.length
      passCount = rows.filter((r) => r.passed === true).length
    } else if (bucket.icon === 'totals') {
      const joined = bucket.lines.join(' ')
      const chains = parseTotals(joined)
      if (chains.length) {
        blocks.push({ type: 'totals', chains })
        checkCount = chains.length
        passCount = chains.filter((c) => c.matched === true).length
      }
      const tail = joined.split(/Everything checks out/i)
      const prose = toParagraphs(
        chains.length ? (tail.length > 1 ? 'Everything checks out. ' + tail.slice(1).join(' ') : '') : joined,
      )
      if (prose.length) blocks.push({ type: 'prose', paragraphs: prose })
    } else {
      const bullets = bucket.lines.filter((l) => l.startsWith('- ')).map((l) => l.slice(2))
      const proseLines = bucket.lines.filter((l) => !l.startsWith('- '))
      const paragraphs = toParagraphs(proseLines.join(' '))
      if (paragraphs.length) blocks.push({ type: 'prose', paragraphs })
      if (bullets.length) blocks.push({ type: 'bullets', items: bullets })
    }

    if (blocks.length === 0) blocks.push({ type: 'prose', paragraphs: toParagraphs(bucket.lines.join(' ')) })
    sections.push({ id: `sec-${idx}`, title: bucket.title, icon: bucket.icon, blocks, checkCount, passCount })
  })

  return sections
}