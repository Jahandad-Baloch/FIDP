// apps/web/src/lib/jsonPointerMap.ts

export interface SourceLocation {
  line: number // 1-based (Monaco convention)
  column: number // 1-based (Monaco convention)
  offset: number // 0-based character offset
  length: number
}

export interface PointerRangeEntry {
  value: SourceLocation
  key?: SourceLocation
}

export class JsonPointerMap {
  private readonly pointerToLoc = new Map<string, PointerRangeEntry>()
  private readonly offsetPointers: Array<{ offset: number; end: number; pointer: string }> = []

  constructor(jsonText: string) {
    this.parseAndIndex(jsonText)
  }

  public getLocation(pointer: string): PointerRangeEntry | undefined {
    return this.pointerToLoc.get(pointer)
  }

  public getPointerAtPosition(line: number, column: number, jsonText: string): string | null {
    const lines = jsonText.split('\n')
    let offset = 0
    for (let i = 0; i < line - 1 && i < lines.length; i++) {
      offset += lines[i]!.length + 1 // +1 for '\n'
    }
    offset += Math.max(0, column - 1)

    // Find the deepest matching pointer enclosing this offset
    let bestPointer: string | null = null
    let minSpan = Infinity

    for (const entry of this.offsetPointers) {
      if (offset >= entry.offset && offset <= entry.end) {
        const span = entry.end - entry.offset
        if (span <= minSpan) {
          minSpan = span
          bestPointer = entry.pointer
        }
      }
    }
    return bestPointer
  }

  private parseAndIndex(json: string): void {
    let index = 0
    let line = 1
    let col = 1

    const advance = (n = 1) => {
      for (let i = 0; i < n; i++) {
        if (json[index] === '\n') {
          line++
          col = 1
        } else {
          col++
        }
        index++
      }
    }

    const skipWhitespace = () => {
      while (index < json.length && /\s/.test(json[index]!)) {
        advance()
      }
    }

    const readString = (): { value: string; startLoc: SourceLocation; length: number } | null => {
      skipWhitespace()
      if (json[index] !== '"') return null
      const startOffset = index
      const startLoc = { line, column: col, offset: index, length: 0 }
      advance() // skip opening quote

      let val = ''
      while (index < json.length) {
        const ch = json[index]!
        if (ch === '\\') {
          advance()
          val += json[index] ?? ''
          advance()
        } else if (ch === '"') {
          advance() // skip closing quote
          break
        } else {
          val += ch
          advance()
        }
      }
      const length = index - startOffset
      startLoc.length = length
      return { value: val, startLoc, length }
    }

    const parseValue = (currentPointer: string) => {
      skipWhitespace()
      if (index >= json.length) return

      const startOffset = index
      const startLoc: SourceLocation = { line, column: col, offset: index, length: 0 }
      const ch = json[index]

      if (ch === '{') {
        advance() // skip '{'
        skipWhitespace()
        while (index < json.length && json[index] !== '}') {
          const keyInfo = readString()
          if (!keyInfo) break
          skipWhitespace()
          if (json[index] === ':') advance()

          const escapedKey = keyInfo.value.replace(/~/g, '~0').replace(/\//g, '~1')
          const childPointer = `${currentPointer}/${escapedKey}`

          // Index key location
          this.pointerToLoc.set(childPointer, {
            key: keyInfo.startLoc,
            value: keyInfo.startLoc, // placeholder until value parsed
          })

          parseValue(childPointer)
          skipWhitespace()
          if (json[index] === ',') advance()
          skipWhitespace()
        }
        if (json[index] === '}') advance()
      } else if (ch === '[') {
        advance() // skip '['
        skipWhitespace()
        let arrIdx = 0
        while (index < json.length && json[index] !== ']') {
          const childPointer = `${currentPointer}/${arrIdx}`
          parseValue(childPointer)
          arrIdx++
          skipWhitespace()
          if (json[index] === ',') advance()
          skipWhitespace()
        }
        if (json[index] === ']') advance()
      } else if (ch === '"') {
        readString()
      } else {
        // primitive: number, boolean, null
        while (index < json.length && !/[\s,\}\]]/.test(json[index]!)) {
          advance()
        }
      }

      startLoc.length = index - startOffset
      const existing = this.pointerToLoc.get(currentPointer)
      if (existing) {
        existing.value = startLoc
      } else {
        this.pointerToLoc.set(currentPointer, { value: startLoc })
      }
      this.offsetPointers.push({
        offset: startOffset,
        end: index,
        pointer: currentPointer,
      })
    }

    parseValue('')
  }
}