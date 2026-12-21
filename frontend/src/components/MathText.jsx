import { Fragment, useLayoutEffect, useMemo, useRef } from 'react'
import katex from 'katex'
import 'katex/dist/katex.min.css'
import { tokenize } from '../lib/mathText'

// Long chains such as a=b=c may wrap before any "="
const breakable = (s) => s.split(/(?==)/).map((piece, i) => (
  <Fragment key={i}>{i > 0 && <wbr />}{piece}</Fragment>
))

/** One line of plain-text math with real superscripts and subscripts. */
export function MathLine({ text }) {
  return tokenize(text).map((t, i) => {
    if (t.type === 'sub') return <sub key={i}>{t.value}</sub>
    if (t.type === 'sup') return <sup key={i}>{t.value}</sup>
    if (t.type === 'limits') return <span key={i} className="limits"><sup>{t.high}</sup><sub>{t.low}</sub></span>
    if (t.type === 'remark') return <mark key={i} title="Added by the OCR model, not written by the student">{t.value}</mark>
    return <Fragment key={i}>{breakable(t.value)}</Fragment>
  })
}

/**
 * One handwritten line in LaTeX. It may wrap at = signs; a line that still does not fit
 * (a long \\text{...} or a wide fraction) is shrunk, down to 60%, so it never spills out.
 */
export function LatexLine({ source }) {
  const box = useRef(null)
  useLayoutEffect(() => {
    const el = box.current
    if (!el) return
    const fit = () => {
      el.style.fontSize = ''
      for (let size = 100; size > 60 && el.scrollWidth > el.clientWidth + 1; size -= 5) {
        el.style.fontSize = `${size - 5}%`
      }
    }
    fit()
    const ro = new ResizeObserver(fit)
    ro.observe(el.parentElement)
    return () => ro.disconnect()
  }, [source])
  return <div ref={box} className="latex-line"><Latex source={source} /></div>
}

/** LaTeX typeset with KaTeX. Invalid LaTeX is shown as its source. */
export function Latex({ source }) {
  const html = useMemo(() => {
    try {
      return katex.renderToString(source, { throwOnError: true, strict: false })
    } catch {
      return null
    }
  }, [source])
  if (html === null) return <code>{source}</code>
  return <span dangerouslySetInnerHTML={{ __html: html }} />
}
