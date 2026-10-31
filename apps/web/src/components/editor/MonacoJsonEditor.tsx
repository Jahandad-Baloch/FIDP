// apps/web/src/components/editor/MonacoJsonEditor.tsx
import React, { useEffect, useRef, useState, useMemo } from 'react'
import Editor, { type OnMount } from '@monaco-editor/react'
import type * as monacoEditor from 'monaco-editor'
import type { AnyResult } from '../../lib/contracts'
import { JsonPointerMap } from '../../lib/jsonPointerMap'
import { shouldReveal } from '../../lib/selection'
import { useSelectionStore } from '../../lib/stores/selectionStore'
import './editor.css'

interface MonacoJsonEditorProps {
  value: string
  result?: AnyResult
  onChange?: (nextValue: string) => void
  readOnly?: boolean
}

export const MonacoJsonEditor: React.FC<MonacoJsonEditorProps> = ({
  value,
  result,
  onChange,
  readOnly = false,
}) => {
  const editorRef = useRef<monacoEditor.editor.IStandaloneCodeEditor | null>(null)
  const decorationsCollectionRef = useRef<monacoEditor.editor.IEditorDecorationsCollection | null>(null)
  const isInternalUpdateRef = useRef(false)
  const [editorReady, setEditorReady] = useState(false)

  const selection = useSelectionStore()
  const dispatch = useSelectionStore((s) => s.dispatch)

  const pointerMap = useMemo(() => {
    return new JsonPointerMap(value)
  }, [value])

  const handleEditorMount: OnMount = (editor: monacoEditor.editor.IStandaloneCodeEditor) => {
    editorRef.current = editor
    decorationsCollectionRef.current = editor.createDecorationsCollection()
    setEditorReady(true) // Signal that editor instance is mounted and ready

    // 1. Editor Cursor / Selection Change -> Dispatch to Selection Bus
    editor.onDidChangeCursorPosition((e: monacoEditor.editor.ICursorPositionChangedEvent) => {
      if (isInternalUpdateRef.current) return

      const pointer = pointerMap.getPointerAtPosition(e.position.lineNumber, e.position.column, value)
      if (pointer && pointer !== selection.pointer) {
        const nodeId = result?.node_ids?.[pointer] ?? null
        const link = result?.provenance?.links?.[pointer]
        const wordIds = link?.spans?.flatMap((s) => s.word_ids) ?? []

        dispatch({
          type: 'select',
          pointer,
          nodeId,
          wordIds,
          origin: 'json',
        })
      }
    })
  }

  // 2. Incoming Selection Bus Updates -> Monaco Line Highlight & Scroll
  useEffect(() => {
    const editor = editorRef.current
    if (!editor || !selection.pointer) return

    if (!shouldReveal(selection, 'json')) return

    const rangeEntry = pointerMap.getLocation(selection.pointer)
    if (!rangeEntry) return

    const targetLine = rangeEntry.value.line

    isInternalUpdateRef.current = true
    editor.revealLineInCenter(targetLine, 0 /* Smooth scroll */)

    // Apply line highlight
    if (decorationsCollectionRef.current) {
      decorationsCollectionRef.current.set([
        {
          range: {
            startLineNumber: targetLine,
            startColumn: 1,
            endLineNumber: targetLine,
            endColumn: 1,
          },
          options: {
            isWholeLine: true,
            className: 'selected-json-line',
            glyphMarginClassName: 'selected-json-glyph',
          },
        },
      ])
    }

    const timer = setTimeout(() => {
      isInternalUpdateRef.current = false
    }, 50)

    return () => clearTimeout(timer)
  }, [selection, pointerMap, editorReady])

  // 3. Review Item Gutter Badges & Validation Markers
  useEffect(() => {
    const editor = editorRef.current
    if (!editor || !result) return

    const decorations: monacoEditor.editor.IModelDeltaDecoration[] = []

    // A. Review item warning glyphs
    const reviewItems = result.field_meta ?? {}
    for (const [pointer, meta] of Object.entries(reviewItems)) {
      if (meta.review_state === 'confirmed' || meta.review_state === 'edited') continue
      const range = pointerMap.getLocation(pointer)
      if (range) {
        decorations.push({
          range: {
            startLineNumber: range.value.line,
            startColumn: range.value.column,
            endLineNumber: range.value.line,
            endColumn: range.value.column + range.value.length,
          },
          options: {
            glyphMarginClassName: 'review-gutter-badge',
            glyphMarginHoverMessage: { value: `**Review Required**: confidence ${meta.confidence ?? 'N/A'}` },
          },
        })
      }
    }

    // B. Validation check error glyphs
    const checks = result.validation?.checks ?? []
    for (const check of checks) {
      if (check.status === 'failed') {
        for (const ptr of check.pointers ?? []) {
          const range = pointerMap.getLocation(ptr)
          if (range) {
            decorations.push({
              range: {
                startLineNumber: range.value.line,
                startColumn: 1,
                endLineNumber: range.value.line,
                endColumn: 1,
              },
              options: {
                isWholeLine: true,
                inlineClassName: 'validation-error-inline',
                glyphMarginClassName: 'validation-error-glyph',
                glyphMarginHoverMessage: { value: `**Check Failed**: ${check.message}` },
              },
            })
          }
        }
      }
    }

    const currentDecorations = editor.createDecorationsCollection(decorations)
    return () => {
      currentDecorations.clear()
    }
  }, [result, pointerMap])

  return (
    <div className="monaco-pane-container">
      <Editor
        height="100%"
        defaultLanguage="json"
        value={value}
        onChange={(v: string | undefined) => onChange?.(v ?? '')}
        onMount={handleEditorMount}
        theme="vs-dark"
        options={{
          readOnly,
          minimap: { enabled: false },
          glyphMargin: true,
          lineNumbers: 'on',
          scrollBeyondLastLine: false,
          folding: true,
          wordWrap: 'on',
          automaticLayout: true,
        }}
      />
    </div>
  )
}