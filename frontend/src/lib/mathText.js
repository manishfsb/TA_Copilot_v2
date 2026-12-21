// Display helpers for plain-text math ("1-(10/x)^4=0.5; x=11.9 in") from OCR and rubrics.
// They only choose line breaks and raise/lower exponents and subscripts. No value or symbol
// is changed, so what the page shows is what the grader read.

const OPEN = '([{'
const CLOSE = ')]}'

/** Split work into lines at "; ", ". ", newlines, and before → or ⇒, never inside brackets. */
export function splitSteps(text) {
  const lines = []
  let depth = 0
  let line = ''
  const push = () => {
    if (line.trim()) lines.push(line.trim())
    line = ''
  }
  const chars = [...(text || '')]
  chars.forEach((c, i) => {
    const next = chars[i + 1]
    if (OPEN.includes(c)) depth += 1
    // Clamp at 0: labels such as "a)" close a bracket that never opened
    else if (CLOSE.includes(c)) depth = Math.max(0, depth - 1)

    if (c === '\n') { depth = 0; push(); return }
    if (depth === 0) {
      const ends = next === undefined || /\s/.test(next)
      if (c === ';' && ends) { push(); return }
      if (c === '.' && ends && chars[i - 1] !== '.') { push(); return }
      if (c === '→' || c === '⇒') push()
    }
    line += c
  })
  push()
  return lines
}

// _x ^x with a {group}, a (group), or a single number, word or ∞, optionally negative
const VALUE = String.raw`(\{[^{}]*\}|\([^()]*\)|[-−]?(?:\d+(?:\.\d+)?|∞|[A-Za-z]+))`
// A subscript followed at once by a superscript is a pair: the limits in ∫_0^12 or ]_10^∞
const SCRIPT = new RegExp(`_${VALUE}\\^${VALUE}|([_^])${VALUE}`, 'g')
const ungroup = (s) => s.replace(/^\{|\}$/g, '')
// Remarks the OCR model adds about its own reading; the student did not write these
const REMARK = /(\(as written[^)]*\))/g

/** Tokens for one line: { type: 'text' | 'sub' | 'sup' | 'remark', value } or { type: 'limits', low, high }. */
export function tokenize(line) {
  return line.split(REMARK).flatMap((chunk) => {
    if (!chunk) return []
    if (chunk.startsWith('(as written')) return [{ type: 'remark', value: chunk }]
    const out = []
    let last = 0
    for (const m of chunk.matchAll(SCRIPT)) {
      if (m.index > last) out.push({ type: 'text', value: chunk.slice(last, m.index) })
      const [, low, high, mark, value] = m
      if (mark) out.push({ type: mark === '_' ? 'sub' : 'sup', value: ungroup(value) })
      else out.push({ type: 'limits', low: ungroup(low), high: ungroup(high) })
      last = m.index + m[0].length
    }
    if (last < chunk.length) out.push({ type: 'text', value: chunk.slice(last) })
    return out
  })
}
