// apps/web/src/lib/provenance.ts
import type { Candidate, Link, ProvenanceMap, Span } from './contracts'
import type { HighlightRect, SelectionState, WordIndex } from './types'

type Links = ProvenanceMap['links']

export const depth = (pointer: string) => (pointer === '' ? 0 : pointer.split('/').length - 1)
export const parentPointer = (pointer: string) => (pointer.lastIndexOf('/') > 0 ? pointer.slice(0, pointer.lastIndexOf('/')) : null)

/** word id -> pointers whose spans (or ambiguity candidates) cite it. Built once per provenance map. */
export function buildWordIndex(links: Links): WordIndex {
  const byWord = new Map<string, string[]>()
  for (const [pointer, link] of Object.entries(links)) {
    // Collect primary spans and all spans from candidate groups
    const candidateSpans: Span[] = (link.candidates ?? []).flatMap((c: Candidate) => c.spans)
    const allSpans: Span[] = [...link.spans, ...candidateSpans]

    for (const span of allSpans) {
      for (const w of span.word_ids) {
        const list = byWord.get(w)
        if (!list) byWord.set(w, [pointer])
        else if (!list.includes(pointer)) list.push(pointer)
      }
    }
  }
  return { byWord }
}

/** Nodes a click on `wordId` could mean: most specific (deepest) first; repeated clicks cycle through them. */
export function candidatesAtWord(index: WordIndex, wordId: string): string[] {
  return [...(index.byWord.get(wordId) ?? [])].sort((a, b) => depth(b) - depth(a) || (a < b ? -1 : 1))
}

export interface HighlightOptions { visible?: (link: Link) => boolean }

export function highlightsFor(sel: SelectionState, links: Links, opts: HighlightOptions = {}): HighlightRect[] {
  const out: HighlightRect[] = []
  const show = (l: Link) => (opts.visible ? opts.visible(l) : true)

  const add = (
    kind: HighlightRect['kind'],
    pointer: string,
    link: Link,
    pulse: boolean,
    spans: Span[] = link.spans,
    candidateIndex?: number
  ) => {
    if (!show(link)) return
    spans.forEach((span, si) =>
      span.rects.forEach((rect, ri) =>
        out.push({
          key: candidateIndex !== undefined
            ? `${kind}:${pointer}:${candidateIndex}:${si}:${ri}`
            : `${kind}:${pointer}:${si}:${ri}`,
          page: span.page,
          rect,
          kind,
          status: link.status,
          pointer,
          pulse,
          candidateIndex,
        })
      )
    )
  }

  const p = sel.pointer
  const link = p !== null ? links[p] : undefined
  if (p !== null && link) {
    add('selected', p, link, sel.origin !== 'pdf')

    // Render each alternative candidate group with its respective candidateIndex
    if (link.status === 'ambiguous' && link.candidates) {
      link.candidates.forEach((cand: Candidate, ci: number) => {
        add('candidate', p, link, false, cand.spans, ci)
      })
    }

    const parent = parentPointer(p)
    const parentLink = parent !== null ? links[parent] : undefined
    if (parent !== null && parentLink) add('row', parent, parentLink, false)

    const d = depth(p)
    for (const [cp, cl] of Object.entries(links)) {
      if (cp.startsWith(p + '/') && depth(cp) === d + 1) add('context', cp, cl, false)
    }
  }

  const h = sel.hoverPointer
  if (h !== null && h !== p && links[h]) add('hover', h, links[h]!, false)

  return out
}