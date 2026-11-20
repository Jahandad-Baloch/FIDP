// apps/web/src/components/editor/MonacoJsonEditor.tsx
import React, { useEffect, useRef, useState, useMemo } from 'react'
import Editor, { type BeforeMount, type OnMount } from '@monaco-editor/react'
import type * as monacoEditor from 'monaco-editor'
import type { AnyResult } from '../../lib/contracts'
import { JsonPointerMap } from '../../lib/jsonPointerMap'
import { shouldReveal } from '../../lib/selection'
import { useSelectionStore } from '../../lib/stores/selectionStore'
import { useThemeStore } from '../../lib/stores/themeStore'
import './editor.css'

interface MonacoJsonEditorProps {
  value: string
  result?: AnyResult
  onChange?: (nextValue: string) => void
  readOnly?: boolean
}

export const MonacoJsonEditor: React.FC<MonacoJsonEditorProps> = ({
  value, result, onChange, readOnly = false,
}) => {
  const editorRef = useRef<monacoEditor.editor.IStandaloneCodeEditor | null>(null)
  const decorationsCollectionRef = useRef<monacoEditor.editor.IEditorDecorationsCollection | null>(null)
  const isInternalUpdateRef = useRef(false)
  const [editorReady, setEditorReady] = useState(false)
  const theme = useThemeStore((s) => s.theme)

  const [debouncedValue, setDebouncedValue] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedValue(value), 150)
    return () => clearTimeout(timer)
  }, [value])

  const selection = useSelectionStore()
  const dispatch = useSelectionStore((s) => s.dispatch)
  const pointerMap = useMemo(() => new JsonPointerMap(debouncedValue), [debouncedValue])

  const pointerMapRef = useRef(pointerMap)
  const valueRef = useRef(value)
  const resultRef = useRef(result)

  useEffect(() => {
    pointerMapRef.current = pointerMap
    valueRef.current = value
    resultRef.current = result
  }, [pointerMap, value, result])

  // Themes are registered before the editor is created so the `theme` prop is
  // valid on first paint and reactive on every toggle.
  const handleBeforeMount: BeforeMount = (monaco) => {
    monaco.editor.defineTheme('fidp-dark', {
      base: 'vs-dark',
      inherit: true,
      rules: [],
      colors: {
        'editor.background': '#0f141d',
        'editorGutter.background': '#0f141d',
        'editor.lineHighlightBackground': '#141b26',
        'editorLineNumber.foreground': '#5c6b84',
        'editorLineNumber.activeForeground': '#b9c4d6',
        'editor.selectionBackground': '#2a3b5e',
        'editorIndentGuide.background1': '#1a2331',
        'editorWidget.background': '#141b26',
        'editorWidget.border': '#33425c',
        'scrollbarSlider.background': '#33425c66',
        'scrollbarSlider.hoverBackground': '#d9a64866',
      },
    })
    monaco.editor.defineTheme('fidp-light', {
      base: 'vs',
      inherit: true,
      rules: [],
      colors: {
        'editor.background': '#ffffff',
        'editorGutter.background': '#ffffff',
        'editor.lineHighlightBackground': '#f2f5f9',
        'editorLineNumber.foreground': '#98a2b3',
        'editorLineNumber.activeForeground': '#475467',
        'editor.selectionBackground': '#d6e4ff',
        'editorIndentGuide.background1': '#e4e9f0',
        'editorWidget.background': '#f7f9fc',
        'editorWidget.border': '#b9c4d4',
        'scrollbarSlider.background': '#b9c4d466',
        'scrollbarSlider.hoverBackground': '#a1620766',
      },
    })
  }

  const handleEditorMount: OnMount = (editor) => {
    editorRef.current = editor
    decorationsCollectionRef.current = editor.createDecorationsCollection()
    setEditorReady(true)

    editor.onDidChangeCursorPosition((e) => {
      if (isInternalUpdateRef.current) return
      const activeMap = pointerMapRef.current
      const activeVal = valueRef.current
      const activeRes = resultRef.current
      const currentPointer = useSelectionStore.getState().pointer
      const pointer = activeMap.getPointerAtPosition(e.position.lineNumber, e.position.column, activeVal)
      if (pointer && pointer !== currentPointer) {
        const nodeId = activeRes?.node_ids?.[pointer] ?? null
        const link = activeRes?.provenance?.links?.[pointer]
        const wordIds = link?.spans?.flatMap((s) => s.word_ids) ?? []
        dispatch({ type: 'select', pointer, nodeId, wordIds, origin: 'json' })
      }
    })
  }

  // Incoming selection bus → line highlight & reveal.
  useEffect(() => {
    const editor = editorRef.current
    if (!editor) return
    if (!selection.pointer) {
      decorationsCollectionRef.current?.clear()
      return
    }
    const rangeEntry = pointerMap.getLocation(selection.pointer)
    if (!rangeEntry) return
    const targetLine = rangeEntry.value.line
    if (shouldReveal(selection, 'json')) {
      isInternalUpdateRef.current = true
      editor.revealLineInCenter(targetLine, 0)
      setTimeout(() => { isInternalUpdateRef.current = false }, 50)
    }
    decorationsCollectionRef.current?.set([
      {
        range: { startLineNumber: targetLine, startColumn: 1, endLineNumber: targetLine, endColumn: 1 },
        options: { isWholeLine: true, className: 'selected-json-line', glyphMarginClassName: 'selected-json-glyph' },
      },
    ])
  }, [selection, pointerMap, editorReady])

  // Gutter review badges & validation error markers.
  useEffect(() => {
    const editor = editorRef.current
    if (!editor || !result) return
    const decorations: monacoEditor.editor.IModelDeltaDecoration[] = []

    for (const [pointer, meta] of Object.entries(result.field_meta ?? {})) {
      if (meta.review_state === 'confirmed' || meta.review_state === 'edited') continue
      const range = pointerMap.getLocation(pointer)
      if (range) {
        decorations.push({
          range: {
            startLineNumber: range.value.line, startColumn: range.value.column,
            endLineNumber: range.value.line, endColumn: range.value.column + range.value.length,
          },
          options: {
            glyphMarginClassName: 'review-gutter-badge',
            glyphMarginHoverMessage: { value: `**Review Required**: confidence ${meta.confidence ?? 'N/A'}` },
          },
        })
      }
    }
    for (const check of result.validation?.checks ?? []) {
      if (check.status !== 'failed') continue
      for (const ptr of check.pointers ?? []) {
        const range = pointerMap.getLocation(ptr)
        if (range) {
          decorations.push({
            range: { startLineNumber: range.value.line, startColumn: 1, endLineNumber: range.value.line, endColumn: 1 },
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
    const collection = editor.createDecorationsCollection(decorations)
    return () => { collection.clear() }
  }, [result, pointerMap])

  return (
    <div className="monaco-pane-container">
      <Editor
        height="100%"
        defaultLanguage="json"
        value={value}
        onChange={(v) => onChange?.(v ?? '')}
        beforeMount={handleBeforeMount}
        onMount={handleEditorMount}
        theme={theme === 'light' ? 'fidp-light' : 'fidp-dark'}
        options={{
          readOnly,
          minimap: { enabled: false },
          glyphMargin: true,
          lineNumbers: 'on',
          lineNumbersMinChars: 3,
          scrollBeyondLastLine: false,
          folding: true,
          wordWrap: 'on',
          automaticLayout: true,
          fontSize: 12,
          lineHeight: 19,
          fontFamily: "'SF Mono', 'JetBrains Mono', 'Cascadia Code', Consolas, monospace",
          fontLigatures: true,
          padding: { top: 8, bottom: 8 },
          renderLineHighlight: 'all',
          scrollbar: { verticalScrollbarSize: 10, horizontalScrollbarSize: 10 },
          bracketPairColorization: { enabled: true },
          stickyScroll: { enabled: false },
        }}
      />
    </div>
  )
}