// apps/web/src/lib/flowGraph.ts
// PipelineDefinition (static) + PipelineRun (runtime) -> React Flow nodes/edges. 
// Handles re-run back edges.
import type { PipelineDefinition, PipelineNodeState, PipelineRun } from './contracts'
import type { FlowEdge, FlowNode } from './types'

// const X_STEP = 0;
const Y_STEP = 140;
const X_POS = 250;

function backEdges(def: PipelineDefinition): Set<string> {
  const out = new Map<string, string[]>()
  const nodes = def.nodes ?? []
  const edges = def.edges ?? []
  for (const n of nodes) out.set(n.node_id, [])
  for (const e of edges) out.get(e.source)?.push(e.target)
  const color = new Map<string, 0 | 1 | 2>() // 1 = on DFS stack, 2 = done
  const back = new Set<string>()
  const visit = (id: string) => {
    color.set(id, 1)
    for (const t of out.get(id) ?? []) {
      if (color.get(t) === 1) back.add(`${id}->${t}`)
      else if (!color.has(t)) visit(t)
    }
    color.set(id, 2)
  }
  const hasIncoming = new Set(edges.map(e => e.target))
  for (const n of nodes) if (!hasIncoming.has(n.node_id) && !color.has(n.node_id)) visit(n.node_id)
  for (const n of nodes) if (!color.has(n.node_id)) visit(n.node_id)
  return back
}

function layers(def: PipelineDefinition, back: Set<string>): Map<string, number> {
  const depth = new Map<string, number>()
  const incoming = new Map<string, string[]>()
  const nodes = def.nodes ?? []
  const edges = def.edges ?? []
  for (const e of edges) if (!back.has(`${e.source}->${e.target}`)) (incoming.get(e.target) ?? incoming.set(e.target, []).get(e.target)!).push(e.source)
  const resolve = (id: string): number => {
    const known = depth.get(id)
    if (known !== undefined) return known
    const d = Math.max(-1, ...(incoming.get(id) ?? []).map(resolve)) + 1
    depth.set(id, d)
    return d
  }
  for (const n of nodes) resolve(n.node_id)
  return depth
}

const latest = (run: PipelineRun | null | undefined, id: string): PipelineNodeState | undefined =>
  (run?.nodes ?? []).filter(n => n.node_id === id).sort((a, b) => (b.attempt ?? 1) - (a.attempt ?? 1))[0]

export function buildFlowGraph(def: PipelineDefinition, run?: PipelineRun | null): { nodes: FlowNode[]; edges: FlowEdge[] } {
  const back = backEdges(def)
  const depth = layers(def, back)
  const rowInLayer = new Map<number, number>()
  const nodes: FlowNode[] = (def.nodes ?? []).map(n => {
    const d = depth.get(n.node_id) ?? 0
    const row = rowInLayer.get(d) ?? 0
    rowInLayer.set(d, row + 1)
    const st = latest(run, n.node_id)
    return {
      id: n.node_id, type: 'pipelineNode', position: { x: X_POS, y: d * Y_STEP },
      data: { label: n.label, kind: n.kind, status: st?.status ?? 'pending', attempt: st?.attempt ?? 0,
        latencyMs: st?.metrics?.latency_ms ?? null, error: st?.error?.message ?? null },
    }
  })
  const status = (id: string) => nodes.find(n => n.id === id)?.data.status
  const edges: FlowEdge[] = (def.edges ?? []).map(e => {
    const isBack = back.has(`${e.source}->${e.target}`)
    const active = status(e.target) === 'running' && status(e.source) === 'succeeded'
    const done = status(e.source) === 'succeeded' && status(e.target) !== 'pending' && !isBack
    return {
      id: `${e.source}->${e.target}`,
      source: e.source,
      target: e.target,
      label: e.condition ?? undefined,
      animated: active,
      data: {
        condition: e.condition ?? null,
        backEdge: isBack,
        state: active ? 'active' : done ? 'done' : 'idle',
      },
    }
  })
  return { nodes, edges }
}

export function runProgress(def: PipelineDefinition, run?: PipelineRun | null) {
  const nodes = def.nodes ?? []
  const done = nodes.filter(n => ['succeeded', 'skipped'].includes(latest(run, n.node_id)?.status ?? '')).length
  return { done, total: nodes.length, pct: nodes.length ? done / nodes.length : 0 }
}