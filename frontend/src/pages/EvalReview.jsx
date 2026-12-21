import { useState, useEffect, useRef } from 'react'
import { useSearchParams } from 'react-router-dom'
import DocPane from '../components/DocPane'
import StatsLoader from '../components/StatsLoader'
import { ExpectedAnswer } from '../components/ScoreBreakdown'

const API = 'http://localhost:8000'

// Short labels for eval run directories (evals/<HW>/grades/<run>/)
function runLabel(run) {
  return run
    .replace(/^C_opus_haiku_r(\d)$/, 'C · Haiku only · run $1')
    .replace(/^C_opus_r(\d)$/, 'C · escalation on · run $1')
    .replace(/^A_baseline_r(\d)$/, 'A rubric $1')
    .replace(/^B_sheet_r(\d)$/, 'B rubric $1')
}

const match = (p) => (p.ta_level == null ? null : p.level === p.ta_level)

/**
 * Eval diagnostic page: one student paper, its OCR output, and each part's pipeline
 * grade against the TA's. Reads the eval harness files through /evals (read-only).
 */
export default function EvalReview() {
  const [params, setParams] = useSearchParams()
  const [evals, setEvals] = useState(null)
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [current, setCurrent] = useState(0)
  const [showRubric, setShowRubric] = useState(false)

  useEffect(() => {
    fetch(`${API}/evals`).then((r) => r.json()).then(setEvals).catch(() => setError('Backend not reachable'))
  }, [])

  const hwInfo = evals?.find((e) => e.hw === params.get('hw')) || evals?.[0]
  const hw = hwInfo?.hw
  const paper = params.get('paper') || hwInfo?.papers[0]
  const run = params.get('run') || (hwInfo?.runs.includes('C_opus_r1') ? 'C_opus_r1' : hwInfo?.runs[0])
  const set = (next) => setParams({ hw, paper, run, ...next })

  useEffect(() => {
    if (!hw || !paper || !run) return
    setData(null)
    fetch(`${API}/evals/${hw}/paper/${paper}?run=${run}`)
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((d) => {
        setData(d)
        // Open on the first part where the pipeline and the TA disagree
        const first = d.parts.findIndex((p) => match(p) === false)
        setCurrent(first >= 0 ? first : 0)
      })
      .catch(() => setError(`Could not load ${hw} ${paper} ${run}`))
  }, [hw, paper, run])

  if (error) return <p className="text-red-500 text-sm">{error}</p>
  if (!evals) return <StatsLoader title="Loading evals" />
  if (!evals.length) return <p className="text-gray-500 text-sm">No graded evals yet (evals/&lt;HW&gt;/grades/).</p>

  const parts = data?.parts || []
  const matched = parts.filter((p) => match(p) === true).length
  const withTa = parts.filter((p) => p.ta_level != null).length

  return (
    <div className="flex flex-col gap-4">
      {/* Selectors */}
      <div className="bg-white rounded-xl border border-gray-200 p-4 flex flex-wrap items-center gap-4">
        <h1 className="text-lg font-bold text-gray-900">Eval review</h1>
        <select value={hw} onChange={(e) => setParams({ hw: e.target.value })}
                className="text-sm border border-gray-300 rounded-lg px-2 py-1">
          {evals.map((e) => <option key={e.hw} value={e.hw}>{e.hw}</option>)}
        </select>
        <div className="flex gap-1">
          {hwInfo.papers.map((p) => (
            <button key={p} onClick={() => set({ paper: p })}
                    className={`text-sm px-3 py-1 rounded-lg border ${p === paper
                      ? 'bg-blue-600 text-white border-blue-600'
                      : 'border-gray-300 text-gray-700 hover:bg-gray-50'}`}>
              {p}
            </button>
          ))}
        </div>
        <label className="text-sm text-gray-600 flex items-center gap-2">
          Grading run
          <select value={run} onChange={(e) => set({ run: e.target.value })}
                  className="text-sm border border-gray-300 rounded-lg px-2 py-1">
            {hwInfo.runs.map((r) => <option key={r} value={r}>{runLabel(r)}</option>)}
          </select>
        </label>
      </div>

      {!data ? <StatsLoader title={`Loading ${paper}`} /> : (
        <>
          {/* Grade comparison */}
          <div className="bg-white rounded-xl border border-gray-200 p-4 grid grid-cols-1 sm:grid-cols-3 gap-4">
            <Stat label="Pipeline grade" value={data.grade}
                  sub={`Credit average ${data.credit_average} − T ${data.late_deduction ?? 0}${data.late ? ' (late on Canvas)' : ''}`} />
            <Stat label="TA grade" value={data.ta_grade ?? '—'} sub={data.ta_note || ''} />
            <Stat label="Parts matching the TA" value={withTa ? `${matched} / ${withTa}` : '—'}
                  sub={`Rubric ${data.rubric} · trace ${data.run_id}`} />
          </div>

          {/* Paper left, OCR output right */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <DocPane title={`${paper} - submission`} src={`${API}/evals/${hw}/paper/${paper}/file`}
                     heightClass="h-[60vh]" />
            <OcrPane parts={parts} current={current} onSelect={setCurrent} meta={data.ocr_meta} />
          </div>

          {/* Question breakdown */}
          <div>
            <div className="flex items-center justify-between mb-3">
              <h2 className="text-sm font-semibold text-gray-700">Question Breakdown</h2>
              <button onClick={() => setShowRubric(true)} title="Show the grading rubric" aria-label="Show the grading rubric"
                      className="w-6 h-6 rounded-full border border-blue-400 text-blue-600 text-xs font-bold italic font-serif hover:bg-blue-50">
                i
              </button>
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 items-start">
              <div className="lg:col-span-2"><PartCard part={parts[current]} /></div>
              <NotesBox key={`${paper}-${parts[current]?.question_key}`} hw={hw} paper={paper}
                        part={parts[current]}
                        onSaved={(note) => setData((d) => ({
                          ...d, parts: d.parts.map((p, i) => (i === current ? { ...p, review_note: note } : p)),
                        }))} />
            </div>
            <Navigator parts={parts} current={current} onSelect={setCurrent} />
          </div>
        </>
      )}
      {showRubric && <RubricModal onClose={() => setShowRubric(false)} />}
    </div>
  )
}

// The instructor's homework rubric (problem_sets/grading_rubric.pdf), as written there.
const LEVELS = [
  [100, 'Final answer is correct, and methodology is correct and well-documented.'],
  [75, 'Final answer is wrong, but methodology is basically correct and well-documented.'],
  [50, 'Methodology is not shown (even if answer correct) or has substantial errors.'],
  [25, 'Methodology is entirely wrong, but some small effort was made.'],
  [0, 'No work shown.'],
]

function RubricModal({ onClose }) {
  const [info, setInfo] = useState(null)
  useEffect(() => {
    fetch(`${API}/evals/grading-rubric`).then((r) => r.json()).then(setInfo).catch(() => setInfo({}))
    const onKey = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white rounded-xl shadow-xl max-w-3xl w-full max-h-[85vh] overflow-auto p-5"
           onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between mb-3">
          <h3 className="font-bold text-gray-900">Grading rubric</h3>
          <button onClick={onClose} aria-label="Close" className="text-gray-400 hover:text-gray-700 text-xl leading-none">×</button>
        </div>

        <p className="text-xs font-medium text-gray-500 mb-1">Instructor's rubric: one level per part</p>
        <table className="w-full text-sm mb-2">
          <tbody>
            {LEVELS.map(([lv, text]) => (
              <tr key={lv} className="border-t border-gray-100">
                <td className="py-1.5 pr-3 font-bold text-blue-700 align-top w-12">{lv}</td>
                <td className="py-1.5 text-gray-700">{text}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <ul className="text-xs text-gray-600 space-y-0.5 mb-2">
          <li>Problem credit C<sub>i</sub>: if the problem has multiple parts, scores are averaged, then rounded up.</li>
          <li>Credit average C = average of the problem credits C<sub>i</sub> (each problem weighs the same).</li>
          <li>Grade = C − P (professionalism, 0 for now) − T (timeliness, flat 10 when late for now).</li>
        </ul>
        {info?.instructor_pdf && (
          <a href={`${API}/evals/grading-rubric/file`} target="_blank" rel="noreferrer"
             className="text-xs text-blue-600 hover:underline">Open the instructor's PDF ↗</a>
        )}
      </div>
    </div>
  )
}

function Stat({ label, value, sub }) {
  return (
    <div>
      <p className="text-xs font-medium text-gray-500">{label}</p>
      <p className="text-2xl font-bold text-gray-900">{value}</p>
      {sub && <p className="text-xs text-gray-500 mt-0.5">{sub}</p>}
    </div>
  )
}

function OcrPane({ parts, current, onSelect, meta }) {
  const refs = useRef([])
  useEffect(() => {
    refs.current[current]?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [current])

  return (
    <div className="h-[60vh] bg-white border border-gray-200 rounded-xl shadow-sm flex flex-col">
      <div className="px-3 py-2 border-b border-gray-200 text-xs text-gray-500">
        OCR output · {meta?.pages} page{meta?.pages === 1 ? '' : 's'} · one call, shared by every grading run
      </div>
      <div className="overflow-auto p-2 flex flex-col gap-2">
        {parts.map((p, i) => {
          const m = match(p)
          return (
            <button key={p.question_key} ref={(el) => (refs.current[i] = el)} onClick={() => onSelect(i)}
                    className={`text-left rounded-lg border p-2 transition-colors ${i === current
                      ? 'border-blue-500 bg-blue-50'
                      : m === false ? 'border-red-200 hover:border-red-400' : 'border-gray-200 hover:border-blue-300'}`}>
              <div className="flex items-center justify-between text-xs mb-1">
                <span className="font-mono font-semibold text-gray-800">{p.question_key}</span>
                <span className="text-gray-500">
                  confidence {p.ocr?.confidence ?? '—'}
                  {m === false && <span className="ml-2 text-red-600 font-medium">differs from TA</span>}
                </span>
              </div>
              <p className="text-xs text-gray-700 whitespace-pre-wrap">{p.ocr?.text ?? p.ocr?.lines?.join('\n') ?? '(no OCR answer for this key)'}</p>
              {p.ocr?.latex && <p className="text-xs font-mono text-gray-500 mt-1 break-all">LaTeX: {p.ocr.latex}</p>}
            </button>
          )
        })}
      </div>
    </div>
  )
}

function PartCard({ part }) {
  if (!part) return null
  const m = match(part)
  const label = part.problem_label + (part.sub_part ? ` (${part.sub_part})` : '')
  const nc = part.numeric_check
  const ic = part.intermediate_check
  return (
    <div className={`rounded-xl border p-4 ${m === false ? 'border-red-300 bg-red-50' : 'border-gray-200 bg-white'}`}>
      <div className="flex items-center justify-between mb-3">
        <span className="font-semibold text-gray-800">{label}</span>
        <div className="flex items-center gap-3 text-sm">
          <Level name="Grader" value={part.level} />
          <Level name="TA" value={part.ta_level} highlight={m === false} />
        </div>
      </div>

      <Section title="Expected answer (rubric)">
        <ExpectedAnswer rubricItem={part.rubric_item} />
      </Section>

      <Section title={`Student's extracted answer (OCR, confidence ${part.ocr?.confidence ?? '—'})`}>
        <div className="bg-gray-50 border border-gray-200 rounded p-2 text-xs text-gray-700">
          <p className="whitespace-pre-wrap">{part.ocr?.text ?? part.ocr?.lines?.join('\n') ?? '(no OCR answer for this key)'}</p>
          {part.ocr?.latex && <p className="font-mono text-gray-500 mt-2 break-all">LaTeX: {part.ocr.latex}</p>}
        </div>
      </Section>

      <Section title="Checks before grading">
        <ul className="text-xs text-gray-700 space-y-1">
          <li><b>Model:</b> {part.model || '—'} ({part.route_reason || 'no route recorded'})</li>
          <li><b>Numeric check:</b>{' '}
            {!nc ? 'not recorded'
              : nc.skipped ? `skipped: ${nc.skipped}`
              : `read "${nc.final_answer}" from the LaTeX → ${nc.student_value ?? 'not a number'}; ${nc.matched ? `matches ${nc.matched_key}` : 'no match'}`}
          </li>
          <li><b>Intermediate steps found in the work:</b>{' '}
            {!ic ? 'none in rubric'
              : `${(ic.found || []).join(', ') || 'none'} found; ${(ic.missing || []).join(', ') || 'none'} missing (logged only, not shown to the grader)`}
          </li>
        </ul>
      </Section>

      <Section title={`Grader explanation (grading confidence ${part.grading_confidence ?? '—'})`}>
        <p className="text-sm text-gray-700">{part.explanation}</p>
        {part.flagged && <p className="text-xs text-red-600 mt-1">Flagged: {(part.flag_reasons || []).join('; ')}</p>}
      </Section>

      {part.ta_note && (
        <Section title="TA note">
          <p className="text-sm text-gray-700">{part.ta_note}</p>
        </Section>
      )}
    </div>
  )
}

// Reviewer's notes for one part, saved to evals/<HW>/review_notes.json as you type.
function NotesBox({ hw, paper, part, onSaved }) {
  const [text, setText] = useState(part?.review_note || '')
  const [status, setStatus] = useState('')
  const timer = useRef(null)

  const save = (value) => {
    setStatus('Saving…')
    fetch(`${API}/evals/${hw}/paper/${paper}/note/${encodeURIComponent(part.question_key)}`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ note: value }),
    })
      .then((r) => { if (!r.ok) throw new Error(); onSaved(value.trim()); setStatus('Saved') })
      .catch(() => setStatus('Not saved - is the backend running?'))
  }
  const onChange = (e) => {
    const value = e.target.value
    setText(value)
    clearTimeout(timer.current)
    timer.current = setTimeout(() => save(value), 800)
  }
  useEffect(() => () => clearTimeout(timer.current), [])
  if (!part) return null

  return (
    <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 lg:sticky lg:top-4">
      <div className="flex items-center justify-between mb-2">
        <p className="text-sm font-semibold text-gray-800">My notes · {paper} {part.question_key}</p>
        <span className="text-xs text-gray-500">{status}</span>
      </div>
      <textarea value={text} onChange={onChange} rows={12}
                placeholder="Why does the grade differ? OCR misread, rubric issue, grader judgement…"
                className="w-full text-sm border border-amber-200 rounded-lg p-2 bg-white focus:outline-none focus:border-amber-400" />
      <p className="text-xs text-gray-500 mt-1">Saved automatically to evals/{hw}/review_notes.json. Kept per paper and part, across all runs.</p>
    </div>
  )
}

function Level({ name, value, highlight }) {
  return (
    <span className={`px-2 py-0.5 rounded-lg border ${highlight
      ? 'border-red-300 bg-red-100 text-red-800' : 'border-gray-200 bg-white text-gray-800'}`}>
      <span className="text-xs text-gray-500 mr-1">{name}</span>
      <b>{value ?? '—'}</b>
    </span>
  )
}

function Section({ title, children }) {
  return (
    <div className="mb-3">
      <p className="text-xs font-medium text-gray-500 mb-1">{title}</p>
      {children}
    </div>
  )
}

function Navigator({ parts, current, onSelect }) {
  const go = (i) => onSelect(Math.max(0, Math.min(parts.length - 1, i)))
  const p = parts[current]
  return (
    <div className="flex flex-col gap-3 mt-3">
      <div className="flex items-center justify-between gap-3 bg-white border border-gray-200 rounded-xl px-3 py-2">
        <button onClick={() => go(current - 1)} disabled={current === 0}
                className="text-sm px-3 py-1.5 rounded-lg border border-gray-200 text-gray-600 hover:bg-gray-50 disabled:opacity-40">
          ◀ Prev
        </button>
        <span className="text-sm text-gray-600">
          <b className="text-gray-800">Part {current + 1} of {parts.length}</b> - {p?.question_key}
        </span>
        <button onClick={() => go(current + 1)} disabled={current === parts.length - 1}
                className="text-sm px-3 py-1.5 rounded-lg border border-gray-200 text-gray-600 hover:bg-gray-50 disabled:opacity-40">
          Next ▶
        </button>
      </div>
      {/* Jump strip: red = grader differs from TA, green = matches, grey = no TA level */}
      <div className="flex flex-wrap gap-1.5">
        {parts.map((q, i) => {
          const m = match(q)
          const cls = i === current ? 'bg-blue-600 text-white border-blue-600'
            : m === false ? 'bg-red-50 text-red-700 border-red-300'
            : m === true ? 'bg-green-50 text-green-700 border-green-300'
            : 'bg-white text-gray-500 border-gray-200'
          return (
            <button key={q.question_key} onClick={() => go(i)} title={q.question_key}
                    className={`px-2 h-7 text-xs font-medium rounded-md border ${cls}`}>
              {q.question_key}
            </button>
          )
        })}
      </div>
    </div>
  )
}
