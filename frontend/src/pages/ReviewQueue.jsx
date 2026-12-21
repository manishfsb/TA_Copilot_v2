import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ArrowRight, BookOpen, Check, ChevronRight, Flag, Layers, ScanText } from 'lucide-react'
import DocPane from '../components/DocPane'
import { Latex, LatexLine, MathLine } from '../components/MathText'
import { splitSteps } from '../lib/mathText'
import './ReviewQueue.css'

const API = 'http://localhost:8000'
const HW = 'HW3'
// Grading runs with Rubric C, one per OCR version. Each supplies the OCR it was graded on and the flags.
const VERSIONS = [
  { key: 'lines', run: 'C_opus_lines_r1', label: 'LaTeX lines (one field)' },
  { key: 'two', run: 'C_opus_r1', label: 'Text + LaTeX (two fields)' },
]

const LEVELS = [
  [100, 'Correct answer and documented method'],
  [75, 'Wrong answer, sound documented method'],
  [50, 'Missing method or substantial errors'],
  [25, 'Incorrect method with some effort'],
  [0, 'No work shown'],
]

const REASONS = {
  flagged: 'Low OCR confidence',
  clear: 'Not flagged',
}

const shortKey = (key) => key.replace(/^AT/, '')
const reasonOf = (part) => (part.flagged ? 'flagged' : 'clear')
const percent = (part) => (part.ocr ? `${Math.round(part.ocr.confidence * 100)}%` : 'none')

// claude-haiku-5-5 → Haiku 5.5
const modelName = (id) => (id || 'not recorded')
  .replace(/^claude-([a-z]+)-(\d+)-(\d+)$/, (_, name, a, b) => `${name[0].toUpperCase()}${name.slice(1)} ${a}.${b}`)

async function loadQueue(run, signal) {
  const get = async (path) => {
    const r = await fetch(`${API}${path}`, { signal })
    if (!r.ok) throw new Error(`${path} returned ${r.status}`)
    return r.json()
  }
  const hw = (await get('/evals')).find((e) => e.hw === HW)
  if (!hw) return { items: [], versions: [] }
  const versions = VERSIONS.filter((v) => hw.runs.includes(v.run))
  const version = versions.find((v) => v.run === run) || versions[0]
  if (!version) return { items: [], versions }
  const papers = await Promise.all(hw.papers.map((p) => get(`/evals/${HW}/paper/${p}?run=${version.run}`)))
  return { version: version.key, versions, items: papers.flatMap((d) => d.parts.map((part) => ({
    ...part, paper: d.paper, ocrModel: Object.keys(d.ocr_meta.models || {}).map(modelName).join(', '), id: `${d.paper}:${part.question_key}`,
  }))) }
}

/**
 * Review queue: each student's OCR answer beside the matching Rubric C item.
 * Reads saved eval files through /evals; it never calls a model.
 */
export default function ReviewQueue() {
  const [params, setParams] = useSearchParams()
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const items = data?.items
  const wanted = VERSIONS.find((v) => v.key === params.get('ocr')) || VERSIONS[0]
  const [student, setStudent] = useState('')
  const [reason, setReason] = useState('')

  useEffect(() => {
    const ctrl = new AbortController()
    setData(null)
    loadQueue(wanted.run, ctrl.signal).then(setData).catch((e) => {
      if (e.name !== 'AbortError') setError(e.message)
    })
    return () => ctrl.abort()
  }, [wanted.run])

  const shown = useMemo(() => (items || []).filter((p) =>
    (!student || p.paper === student) && (!reason || reasonOf(p) === reason)), [items, student, reason])

  const found = shown.findIndex((p) => p.id === params.get('item'))
  const index = Math.max(0, found)
  const active = shown[index]
  const select = (part) => setParams({ item: part.id, ocr: wanted.key }, { replace: true })
  const setVersion = (key) => setParams({ ...(active ? { item: active.id } : {}), ocr: key }, { replace: true })
  const papers = [...new Set((items || []).map((p) => p.paper))]
  const clear = () => { setStudent(''); setReason('') }

  return (
    <div className="rq">
      <header>
        <Link to="/" className="brand"><Layers strokeWidth={1.8} aria-hidden />AutoGrader</Link>
        <span>CAEE 361 &nbsp; / &nbsp; Statistical Analysis of Engineering Systems</span>
        <b>TA</b>
      </header>
      <main>
        <div className="heading">
          <h1>Review queue</h1>
          {items && <small>{shown.length} of {items.length} answers</small>}
          {data?.versions.length > 1 && (
            <label className="version">OCR version
              <select value={data.version} onChange={(e) => setVersion(e.target.value)}>
                {data.versions.map((v) => <option key={v.key} value={v.key}>{v.label}</option>)}
              </select>
            </label>
          )}
        </div>

        {error ? (
          <section className="empty" role="alert">
            <h2>Could not load the papers</h2>
            <p>{error}. Check that the backend is running on port 8000.</p>
          </section>
        ) : !items ? (
          <section className="empty" role="status"><p>Loading student papers…</p></section>
        ) : (
          <div className="layout">
            <section className="list">
              <h2>Student papers</h2>
              <div className="filters">
                <label>Student
                  <select value={student} onChange={(e) => setStudent(e.target.value)}>
                    <option value="">All students</option>
                    {papers.map((p) => <option key={p} value={p}>Student {p}</option>)}
                  </select>
                </label>
                <label>Reason
                  <select value={reason} onChange={(e) => setReason(e.target.value)}>
                    <option value="">All answers</option>
                    {Object.entries(REASONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </label>
              </div>
              {active && (
                <label className="picker">Select answer
                  <select value={active.id} onChange={(e) => select(shown.find((p) => p.id === e.target.value))}>
                    {shown.map((p) => <option key={p.id} value={p.id}>Student {p.paper} · {shortKey(p.question_key)}</option>)}
                  </select>
                </label>
              )}
              <Rows items={shown} active={active} onSelect={select} />
            </section>

            {active ? (
              <div className="reading">
                <div className="detail">
                  <Work part={active} />
                  <Rubric part={active} />
                </div>
                <div className="pages">
                  <button disabled={index === 0} onClick={() => select(shown[index - 1])}>← Previous</button>
                  <small>{index + 1} / {shown.length}</small>
                  <button className="primary" disabled={index === shown.length - 1}
                          onClick={() => select(shown[index + 1])}>
                    Next answer <ArrowRight strokeWidth={1.8} aria-hidden />
                  </button>
                </div>
              </div>
            ) : (
              <section className="empty">
                <h2>No answers match these filters</h2>
                <button className="primary" onClick={clear}>Clear filters</button>
              </section>
            )}
          </div>
        )}
      </main>
    </div>
  )
}

function Rows({ items, active, onSelect }) {
  const box = useRef(null)
  // Keep the selected row visible inside the list without scrolling the page
  useEffect(() => {
    const el = box.current
    const row = el?.querySelector('.on')
    if (!row) return
    const top = row.offsetTop - el.offsetTop
    if (top < el.scrollTop) el.scrollTop = top
    else if (top + row.offsetHeight > el.scrollTop + el.clientHeight) el.scrollTop = top + row.offsetHeight - el.clientHeight
  }, [active])

  return (
    <div className="rows" ref={box}>
      {items.map((p) => {
        const on = p.id === active?.id
        return (
          <button key={p.id} className={on ? 'row on' : 'row'} aria-pressed={on} onClick={() => onSelect(p)}>
            <span className="person">Student {p.paper}</span>
            <span className="code">HW 3 · {shortKey(p.question_key)}</span>
            <span className={p.flagged ? 'reason' : 'reason clear'}>
              <ScanText strokeWidth={1.8} aria-hidden />{REASONS[reasonOf(p)]} · {percent(p)}
            </span>
            {on ? <Check strokeWidth={1.8} aria-hidden /> : <ChevronRight strokeWidth={1.8} aria-hidden />}
          </button>
        )
      })}
    </div>
  )
}

function Work({ part }) {
  const [scan, setScan] = useState(false)
  // Line-by-line OCR is LaTeX as the student laid it out; the older text field is split on punctuation
  const latexLines = part.ocr?.lines
  const lines = latexLines || splitSteps(part.ocr?.text)
  const short = lines.length <= 5 && lines.every((l) => l.length <= 45)

  return (
    <section className="work">
      <div className="line">
        <h2>Student {part.paper}</h2>
        <small>HW 3 · {shortKey(part.question_key)}</small>
      </div>
      <div className="views" role="group" aria-label="Paper view">
        <button aria-pressed={!scan} onClick={() => setScan(false)}>What the grader read</button>
        <button aria-pressed={scan} onClick={() => setScan(true)}>Original scan</button>
      </div>

      {scan ? (
        <DocPane src={`${API}/evals/${HW}/paper/${part.paper}/file`} title={`Student ${part.paper}`}
                 heightClass="h-[60vh]" />
      ) : (
        <div className={`sheet${short ? '' : ' long'}${latexLines ? ' latex' : ''}`}>
          {lines.length
            ? lines.map((l, i) => (latexLines ? <LatexLine key={i} source={l} /> : <div key={i}><MathLine text={l} /></div>))
            : <div>No answer was read for this part</div>}
        </div>
      )}

      <div className={part.flagged ? 'note' : 'note clear'}>
        <Flag strokeWidth={1.8} aria-hidden />
        OCR confidence = {percent(part)} · OCR: {part.ocrModel || 'not recorded'} · Grading: {modelName(part.model)}
      </div>

      {!latexLines && part.ocr?.latex && (
        <div className="equations">
          <h4>Equations sent to the grader with this text</h4>
          <Latex source={part.ocr.latex} />
        </div>
      )}
    </section>
  )
}

function Rubric({ part }) {
  const item = part.rubric_item
  return (
    <section className="rubric">
      <div className="line">
        <h2><BookOpen strokeWidth={1.8} aria-hidden /> Rubric C</h2>
        <small>HW 3 solution set</small>
      </div>
      <h3>{shortKey(item.question_key)}</h3>
      <p>{item.problem_label}{item.sub_part ? `, part (${item.sub_part})` : ''}</p>
      <div className="answer">
        {splitSteps(item.correct_answer).map((l, i) => <div key={i}><MathLine text={l} /></div>)}
        {item.final_values?.length > 0 && <b>Final answer: {item.final_values.join(' or ')}</b>}
      </div>
      <h4>Scoring guide</h4>
      {LEVELS.map(([level, text]) => (
        <div className="tier" key={level}><b>{level}</b>{text}</div>
      ))}
    </section>
  )
}
