// apps/web/rekey.ts
// Pointer-keyed maps (field_meta, node_ids, provenance) break when array items move. Remap them per edit.
export type ArrayOp =
  | { kind: 'insert'; array: string; index: number }
  | { kind: 'remove'; array: string; index: number }
  | { kind: 'move'; array: string; from: number; to: number }

/** New pointer for `pointer` after `op`, or null if the node was deleted. Pointers outside the array are untouched. */
export function remapPointer(pointer: string, op: ArrayOp): string | null {
  const prefix = op.array + '/'
  if (!pointer.startsWith(prefix)) return pointer
  const rest = pointer.slice(prefix.length)
  const slash = rest.indexOf('/')
  const head = slash === -1 ? rest : rest.slice(0, slash)
  if (!/^\d+$/.test(head)) return pointer
  const i = Number(head)
  let j: number | null = i
  switch (op.kind) {
    case 'insert': j = i >= op.index ? i + 1 : i; break
    case 'remove': j = i === op.index ? null : i > op.index ? i - 1 : i; break
    case 'move':
      if (i === op.from) j = op.to
      else if (op.from < op.to && i > op.from && i <= op.to) j = i - 1
      else if (op.from > op.to && i >= op.to && i < op.from) j = i + 1
      break
  }
  return j === null ? null : `${prefix}${j}${slash === -1 ? '' : rest.slice(slash)}`
}

export function remapRecord<T>(rec: Record<string, T>, op: ArrayOp): Record<string, T> {
  const out: Record<string, T> = {}
  for (const [k, v] of Object.entries(rec)) {
    const nk = remapPointer(k, op)
    if (nk !== null) out[nk] = v
  }
  return out
}

// Append to apps/web/src/lib/rekey.ts

/** Remaps an array of pointers (e.g., dirtyPointers, alignmentPending). Dropped nodes (null) are removed and duplicates deduped. */
export function remapPointers(pointers: string[], op: ArrayOp): string[] {
  const out: string[] = []
  for (const p of pointers) {
    const np = remapPointer(p, op)
    if (np !== null && !out.includes(np)) {
      out.push(np)
    }
  }
  return out
}