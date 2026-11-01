// apps/web/src/lib/usePipelineEvents.ts
import { useEffect, useRef, useState } from 'react'
import type { NodeEvent, PipelineEvent, RunStatusEvent } from './contracts'

interface UsePipelineEventsOptions {
  runId: string | null
  onNodeUpdate?: (event: NodeEvent) => void
  onRunStatus?: (event: RunStatusEvent) => void
}

export function usePipelineEvents({ runId, onNodeUpdate, onRunStatus }: UsePipelineEventsOptions) {
  const [isConnected, setIsConnected] = useState(false)
  const lastSequenceRef = useRef<number>(0)
  const eventSourceRef = useRef<EventSource | null>(null)

  useEffect(() => {
    if (!runId) return

    let isCancelled = false
    const connect = () => {
      if (isCancelled) return

      // Construct stream URL with Last-Event-ID resume support
      const url = `/api/v1/runs/${runId}/events`
      const es = new EventSource(url)
      eventSourceRef.current = es

      es.onopen = () => {
        setIsConnected(true)
      }

      es.onmessage = (e) => {
        try {
          const envelope = JSON.parse(e.data)
          if (envelope.sequence) {
            lastSequenceRef.current = envelope.sequence
          }

          const ev: PipelineEvent = envelope.event || envelope
          if (ev.type === 'node_update' && onNodeUpdate) {
            onNodeUpdate(ev)
          } else if (ev.type === 'run_status' && onRunStatus) {
            onRunStatus(ev)
          }
        } catch (err) {
          console.error('Failed to parse SSE pipeline event:', err)
        }
      }

      es.onerror = () => {
        setIsConnected(false)
        es.close()
        // Retry with backoff if not cancelled
        if (!isCancelled) {
          setTimeout(connect, 3000)
        }
      }
    }

    connect()

    return () => {
      isCancelled = true
      if (eventSourceRef.current) {
        eventSourceRef.current.close()
      }
    }
  }, [runId, onNodeUpdate, onRunStatus])

  return { isConnected }
}