import { useState, useEffect, useRef, useCallback } from 'react'

const SAVE_DEBOUNCE_MS = 800
const SAVED_FADE_MS = 1500

// Mirror of backend CONFIDENCE_THRESHOLD (backend/config.py). Used purely for the
// per-question chip tint, not for any logic — drives a *persistent* "this question
// was hard for OCR" hint that stays red even after the TA edits the score.
const LOW_CONFIDENCE_THRESHOLD = 0.75

export default function ScoreBreakdown({ questionGrades, rubricMap = {}, onOverride, onFeedback }) {
  const count = questionGrades?.length || 0

  // Show one question at a time. Default to the first flagged question - that's what
  // the TA is here to review - falling back to the first question.
  const [current, setCurrent] = useState(0)
  useEffect(() => {
    const firstFlagged = questionGrades?.findIndex((q) => q.flagged) ?? -1
    setCurrent(firstFlagged >= 0 ? firstFlagged : 0)
  }, [count])

  if (!count) {
    return <p className="text-gray-400 text-sm">No question data available.</p>
  }

  const safeIndex = Math.min(current, count - 1)
  const q = questionGrades[safeIndex]
  const label = (q.problem_label || q.question_key) + (q.sub_part ? ` (${q.sub_part})` : '')
  const go = (i) => setCurrent(Math.max(0, Math.min(count - 1, i)))

  return (
    <div className="flex flex-col gap-3">
      <QuestionRow
        key={q.id}
        grade={q}
        rubricItem={rubricMap[q.question_key]}
        onOverride={onOverride}
        onFeedback={onFeedback}
      />

      {/* Navigator */}
      <div className="flex items-center justify-between gap-3 bg-white border border-gray-200 rounded-xl px-3 py-2">
        <button
          onClick={() => go(safeIndex - 1)}
          disabled={safeIndex === 0}
          className="text-sm px-3 py-1.5 rounded-lg border border-gray-200 text-gray-600 hover:bg-gray-50 disabled:opacity-40 disabled:cursor-not-allowed"
        >
          ◀ Prev
        </button>
        <div className="text-sm text-gray-600 text-center min-w-0">
          <span className="font-semibold text-gray-800">Question {safeIndex + 1} of {count}</span>
          <span className="text-gray-400"> - </span>
          <span className="truncate">{label}</span>
        </div>
        <button
          onClick={() => go(safeIndex + 1)}
          disabled={safeIndex === count - 1}
          className="text-sm px-3 py-1.5 rounded-lg border border-gray-200 text-gray-600 hover:bg-gray-50 disabled:opacity-40 disabled:cursor-not-allowed"
        >
          Next ▶
        </button>
      </div>

      {/* Jump strip - low-OCR-confidence questions tinted red (persistent), current
          highlighted. We deliberately use confidence rather than `flagged` so the hint
          stays after the TA edits the score; `flagged` flips off on override. */}
      <div className="flex flex-wrap gap-1.5">
        {questionGrades.map((g, i) => {
          const isCurrent = i === safeIndex
          const lowConf = g.confidence != null && g.confidence < LOW_CONFIDENCE_THRESHOLD
          const cls = isCurrent
            ? 'bg-blue-600 text-white border-blue-600'
            : lowConf
              ? 'bg-red-50 text-red-700 border-red-300 hover:border-red-400'
              : 'bg-white text-gray-500 border-gray-200 hover:border-blue-400'
          const label = g.problem_label || g.question_key
          const conf = g.confidence != null ? ` - OCR confidence ${Math.round(g.confidence * 100)}%` : ''
          return (
            <button
              key={g.id}
              onClick={() => go(i)}
              title={label + conf}
              className={`w-7 h-7 text-xs font-medium rounded-md border transition-colors ${cls}`}
            >
              {i + 1}
            </button>
          )
        })}
      </div>
    </div>
  )
}

function QuestionRow({ grade, rubricItem, onOverride, onFeedback }) {
  const {
    question_key, problem_label, sub_part, score, max_score,
    explanation, confidence, flagged, manually_graded, ta_feedback
  } = grade

  const displayLabel = problem_label || question_key
  const subLabel = sub_part ? ` (${sub_part})` : ''

  return (
    <div className={`rounded-xl border p-4 ${flagged ? 'border-red-300 bg-red-50' : 'border-gray-200 bg-white'}`}>
      <div className="flex items-center justify-between mb-2">
        <span className="font-semibold text-gray-800">{displayLabel}{subLabel}</span>
        <div className="flex items-center gap-3">
          {flagged && (
            <span className="text-xs bg-red-100 text-red-700 px-2 py-0.5 rounded-full font-medium">Needs Review</span>
          )}
          <span className="text-lg font-bold text-blue-700">
            {score} <span className="text-sm font-normal text-gray-400">/ {max_score}</span>
          </span>
        </div>
      </div>

      {rubricItem && (
        <div className="mb-3">
          <p className="text-xs font-medium text-gray-500 mb-1">Expected answer</p>
          <ExpectedAnswer rubricItem={rubricItem} />
        </div>
      )}

      <div className="mb-3">
        <p className="text-xs font-medium text-gray-500 mb-1">Grader explanation</p>
        <p className="text-sm text-gray-700">{explanation}</p>
      </div>

      {confidence !== null && confidence !== undefined && (
        <p className="text-xs text-gray-400">OCR confidence: {Math.round(confidence * 100)}%</p>
      )}

      {manually_graded && (
        <p className="text-xs text-red-600 mt-2 bg-red-50 rounded px-2 py-1">
          Diagram answer - pick the score below after reviewing the student's paper.
        </p>
      )}

      {/* Score input + TA feedback - both auto-save (debounced) */}
      <div className="mt-3 pt-3 border-t border-gray-200 flex flex-col gap-2">
        {onOverride && (
          <ScoreInput
            current={score}
            max={max_score}
            onSave={(newScore) => onOverride(question_key, newScore)}
          />
        )}
        {onFeedback && (
          <FeedbackInput
            current={ta_feedback || ''}
            onSave={(text) => onFeedback(question_key, text)}
          />
        )}
      </div>
    </div>
  )
}

export function ExpectedAnswer({ rubricItem }) {
  const { correct_answer, key_values, final_values, intermediate_values } = rubricItem
  // Rubrics parsed before the split have only key_values
  const finals = final_values ?? key_values
  const lines = formatAnswerLines(correct_answer)
  return (
    <div className="bg-blue-50 border border-blue-100 rounded p-2 text-sm text-gray-700">
      {finals?.length > 0 && (
        <p className="font-mono text-blue-700 font-semibold mb-1 text-xs">
          {final_values ? 'Final answer' : 'Key values'}: {finals.join(', ')}
        </p>
      )}
      {intermediate_values?.length > 0 && (
        <p className="font-mono text-blue-600 mb-2 text-xs">
          Key steps: {intermediate_values.join(', ')}
        </p>
      )}
      <div className="font-mono text-xs space-y-1">
        {lines.map((line, i) => (
          <p key={i}>{line}</p>
        ))}
      </div>
    </div>
  )
}

function formatAnswerLines(text) {
  if (!text) return []

  // Step 1: normalize sentence-ending punctuation to newlines.
  // \s already covers normal space, non-breaking space, tab, existing newlines.
  let lines = text
    .replace(/([.;])\s+(?=\S)/g, '$1\n')
    .split(/\n+/)
    .map(s => s.trim())
    .filter(Boolean)

  // Step 2: defensive fallback - if any line is still very long AND clearly
  // contains multiple equations (period + space + letter), split it again.
  // This catches edge cases where the data has unusual whitespace characters.
  lines = lines.flatMap(line => {
    if (line.length <= 100) return [line]
    const parts = line.split(/(?<=\.)\s+(?=[A-Za-z])/)
    return parts.length > 1 ? parts.map(p => p.trim()).filter(Boolean) : [line]
  })

  return lines
}

// ─────────────────────────────────────────────────────────────────────────────
// Auto-save helpers
// ─────────────────────────────────────────────────────────────────────────────

/**
 * Debounce a function. Calling `debounced(...args)` resets an 800 ms timer; it fires
 * once the user pauses. `flush()` fires any pending call immediately (used on blur and
 * on component unmount so a quick edit before navigating away still persists). `cancel()`
 * drops the pending call.
 */
function useDebouncedCallback(fn, delay) {
  const timerRef = useRef(null)
  const fnRef = useRef(fn)
  const pendingArgsRef = useRef(null)

  useEffect(() => { fnRef.current = fn }, [fn])

  const cancel = useCallback(() => {
    if (timerRef.current) clearTimeout(timerRef.current)
    timerRef.current = null
    pendingArgsRef.current = null
  }, [])

  const flush = useCallback(() => {
    if (timerRef.current) {
      clearTimeout(timerRef.current)
      timerRef.current = null
      const args = pendingArgsRef.current
      pendingArgsRef.current = null
      if (args) fnRef.current(...args)
    }
  }, [])

  const debounced = useCallback((...args) => {
    if (timerRef.current) clearTimeout(timerRef.current)
    pendingArgsRef.current = args
    timerRef.current = setTimeout(() => {
      timerRef.current = null
      const finalArgs = pendingArgsRef.current
      pendingArgsRef.current = null
      if (finalArgs) fnRef.current(...finalArgs)
    }, delay)
  }, [delay])

  // Flush on unmount — navigating to a new question shouldn't drop a pending edit.
  useEffect(() => () => flush(), [flush])

  return { debounced, flush, cancel }
}

function StatusBadge({ status }) {
  // Stable-width slot so the label never shifts as the status changes.
  let inner = null
  if (status === 'saving') inner = <span className="text-gray-400">Saving…</span>
  else if (status === 'saved') inner = <span className="text-green-600">Saved ✓</span>
  else if (status === 'error') inner = <span className="text-red-600">Save failed</span>
  return <span className="text-xs min-w-[5.5rem] text-right">{inner}</span>
}

/**
 * Score picker limited to the instructor's five rubric levels. Saves as soon as a
 * level is picked. A score that isn't a level (graded before the rubric change)
 * shows as a disabled placeholder until the TA picks one.
 */
// Instructor's rubric: each part gets one of five levels (percent of the part's max).
const RUBRIC_LEVELS = [
  { pct: 100, label: 'Correct answer, method documented' },
  { pct: 75, label: 'Wrong answer, method basically correct' },
  { pct: 50, label: 'Method not shown, or substantial errors' },
  { pct: 25, label: 'Method entirely wrong, some effort' },
  { pct: 0, label: 'No work shown' },
]

function ScoreInput({ current, max, onSave }) {
  const [status, setStatus] = useState('idle')   // 'idle' | 'saving' | 'saved' | 'error'
  const fadeTimerRef = useRef(null)
  const options = RUBRIC_LEVELS.map((l) => ({ ...l, value: (max * l.pct) / 100 }))
  const matches = options.some((o) => Math.abs(o.value - current) < 1e-6)

  const handleChange = async (e) => {
    const val = parseFloat(e.target.value)
    if (isNaN(val) || Math.abs(val - current) < 1e-6) return
    setStatus('saving')
    const ok = await onSave(val)
    if (ok) {
      setStatus('saved')
      if (fadeTimerRef.current) clearTimeout(fadeTimerRef.current)
      fadeTimerRef.current = setTimeout(
        () => setStatus((s) => (s === 'saved' ? 'idle' : s)),
        SAVED_FADE_MS,
      )
    } else {
      setStatus('error')
    }
  }

  return (
    <div className="flex items-center gap-2">
      <label className="text-xs text-gray-500">Score:</label>
      <select
        value={matches ? String(options.find((o) => Math.abs(o.value - current) < 1e-6).value) : ''}
        onChange={handleChange}
        className="border border-gray-300 rounded px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-blue-400"
      >
        {!matches && <option value="" disabled>{current} (not a rubric level)</option>}
        {options.map((o) => (
          <option key={o.pct} value={String(o.value)}>{o.value} - {o.label}</option>
        ))}
      </select>
      <span className="text-xs text-gray-400">/ {max}</span>
      <StatusBadge status={status} />
    </div>
  )
}

/**
 * Per-question TA feedback textarea. Same auto-save model as ScoreInput. Cmd/Ctrl+Enter
 * blurs and flushes; auto-grows up to a few lines.
 */
function FeedbackInput({ current, onSave }) {
  const [value, setValue] = useState(current)
  const [status, setStatus] = useState('idle')
  const lastSavedRef = useRef(current)
  const fadeTimerRef = useRef(null)

  useEffect(() => {
    setValue(current)
    lastSavedRef.current = current
  }, [current])

  const performSave = useCallback(async (val) => {
    setStatus('saving')
    const ok = await onSave(val)
    if (ok) {
      lastSavedRef.current = val
      setStatus('saved')
      if (fadeTimerRef.current) clearTimeout(fadeTimerRef.current)
      fadeTimerRef.current = setTimeout(
        () => setStatus((s) => (s === 'saved' ? 'idle' : s)),
        SAVED_FADE_MS,
      )
    } else {
      setStatus('error')
    }
  }, [onSave])

  const { debounced, flush, cancel } = useDebouncedCallback(performSave, SAVE_DEBOUNCE_MS)

  useEffect(() => {
    const h = () => flush()
    window.addEventListener('beforeunload', h)
    return () => window.removeEventListener('beforeunload', h)
  }, [flush])

  const handleChange = (e) => {
    const v = e.target.value
    setValue(v)
    if (v === lastSavedRef.current) { cancel(); return }
    debounced(v)
  }

  const handleBlur = () => {
    if (value !== lastSavedRef.current) {
      cancel()
      performSave(value)
    }
  }

  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-center justify-between">
        <label className="text-xs text-gray-500">Your feedback (optional)</label>
        <StatusBadge status={status} />
      </div>
      <textarea
        rows={2}
        value={value}
        onChange={handleChange}
        onBlur={handleBlur}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
            e.currentTarget.blur()
          }
        }}
        placeholder="Add a comment for this question - saved automatically"
        className="border border-gray-200 rounded px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-blue-400 resize-y bg-gray-50"
      />
    </div>
  )
}
