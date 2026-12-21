import { useState, useEffect, useRef } from 'react'
import { useParams, Link } from 'react-router-dom'
import ScoreBreakdown from '../components/ScoreBreakdown'
import DocPane from '../components/DocPane'
import StatsLoader from '../components/StatsLoader'

const API = 'http://localhost:8000'
const POLL_INTERVAL_MS = 2500

export default function Results() {
  const { submissionId } = useParams()
  const [submission, setSubmission] = useState(null)
  const [rubricMap, setRubricMap] = useState({})    // question_key → rubric item
  const [solutionPath, setSolutionPath] = useState('')
  const [loading, setLoading] = useState(true)
  const [overrideMsg, setOverrideMsg] = useState('')
  const intervalRef = useRef(null)

  const fetchSubmission = () => {
    fetch(`${API}/grades/submission/${submissionId}`)
      .then((r) => r.json())
      .then(async (sub) => {
        setSubmission(sub)
        const aRes = await fetch(`${API}/assignments/${sub.assignment_id}`)
        const assignment = await aRes.json()
        const map = {}
        for (const item of (assignment.rubric || [])) {
          map[item.question_key] = item
        }
        setRubricMap(map)
        setSolutionPath(assignment.solution_set_path || '')
      })
      .finally(() => setLoading(false))
  }

  useEffect(() => { fetchSubmission() }, [submissionId])

  // Auto-poll while grading is still in progress
  const stillGrading = submission && (submission.status === 'pending' || submission.status === 'grading')
  useEffect(() => {
    if (!stillGrading) {
      if (intervalRef.current) clearInterval(intervalRef.current)
      intervalRef.current = null
      return
    }
    intervalRef.current = setInterval(fetchSubmission, POLL_INTERVAL_MS)
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current)
      intervalRef.current = null
    }
  }, [stillGrading, submissionId])

  // Optimistic auto-save: patch the local submission so the header total updates the
  // same render, send the PATCH in the background, reconcile on success, roll back the
  // edited field (only) on failure. Returns ok so the input can show Saving/Saved/Error.
  const handleOverride = async (questionKey, newScore) => {
    let prevScore
    setSubmission((prev) => {
      if (!prev) return prev
      const next_grades = prev.question_grades.map((g) => {
        if (g.question_key !== questionKey) return g
        prevScore = g.score
        return { ...g, score: newScore, flagged: false }
      })
      // The grade (problem averages minus deductions) is computed on the server;
      // the header total updates from its response below.
      return { ...prev, question_grades: next_grades }
    })

    try {
      const res = await fetch(
        `${API}/grades/submission/${submissionId}/override?question_key=${encodeURIComponent(questionKey)}&new_score=${newScore}`,
        { method: 'PATCH' },
      )
      if (!res.ok) throw new Error('override failed')
      const data = await res.json()
      setSubmission((prev) => (prev ? { ...prev, total_score: data.new_total } : prev))
      fetchSubmission()   // reconcile server-recomputed flags/status
      return true
    } catch {
      setSubmission((prev) => {
        if (!prev) return prev
        const next_grades = prev.question_grades.map((g) =>
          g.question_key === questionKey ? { ...g, score: prevScore } : g
        )
        return { ...prev, question_grades: next_grades }
      })
      return false
    }
  }

  const handleFeedback = async (questionKey, feedback) => {
    let prevFeedback
    setSubmission((prev) => {
      if (!prev) return prev
      return {
        ...prev,
        question_grades: prev.question_grades.map((g) => {
          if (g.question_key !== questionKey) return g
          prevFeedback = g.ta_feedback
          return { ...g, ta_feedback: feedback }
        }),
      }
    })
    try {
      const res = await fetch(
        `${API}/grades/submission/${submissionId}/feedback?question_key=${encodeURIComponent(questionKey)}&feedback=${encodeURIComponent(feedback)}`,
        { method: 'PATCH' },
      )
      if (!res.ok) throw new Error('feedback failed')
      return true
    } catch {
      setSubmission((prev) => prev ? ({
        ...prev,
        question_grades: prev.question_grades.map((g) =>
          g.question_key === questionKey ? { ...g, ta_feedback: prevFeedback } : g
        ),
      }) : prev)
      return false
    }
  }

  if (loading) return <StatsLoader title="Loading paper" />
  if (!submission) return <p className="text-red-500 text-sm">Submission not found.</p>

  const {
    student_name, student_id, total_score, max_score, flagged, flag_reason,
    question_grades, graded_at, assignment_id, finalized, finalized_at, status,
    current_question_label, submitted_at,
    credit_average, professionalism_deduction, late, late_deduction
  } = submission

  // Active grading state - show the animated loader with live progress
  if (status === 'pending' || status === 'grading') {
    const subtitle = current_question_label
      ? `Grading ${current_question_label}`
      : status === 'pending'
        ? `${student_name} - queued, waiting for an earlier paper to finish`
        : `${student_name} - extracting handwriting`
    return (
      <div className="flex flex-col gap-4">
        <Link to="/" className="text-sm text-blue-500 hover:underline">← Back to dashboard</Link>
        <StatsLoader
          title={`Grading ${student_name}`}
          subtitle={subtitle}
        />
      </div>
    )
  }
  const pct = max_score ? Math.round((total_score / max_score) * 100) : null

  const handleLate = async (nextLate) => {
    const res = await fetch(
      `${API}/grades/submission/${submissionId}/late?late=${nextLate}`,
      { method: 'PATCH' },
    )
    if (res.ok) {
      fetchSubmission()
    } else {
      const data = await res.json().catch(() => ({}))
      alert(data.detail || 'Could not update late status')
    }
  }

  const handleRegrade = async () => {
    if (!window.confirm('Re-grade this submission against the current rubric? Existing scores will be replaced.')) return
    const res = await fetch(`${API}/grades/submission/${submissionId}/regrade`, { method: 'POST' })
    if (res.ok) {
      setOverrideMsg('Re-grade queued. Refresh in a minute.')
      setTimeout(fetchSubmission, 2000)
    } else {
      const data = await res.json()
      alert(data.detail || 'Re-grade failed')
    }
  }

  return (
    <div className="flex flex-col gap-4">
      {/* Top action bar */}
      <div className="flex items-center justify-between gap-2">
        <Link to="/" className="text-sm text-blue-500 hover:underline">← Back to dashboard</Link>
        <div className="flex items-center gap-2">
          <button
            onClick={handleRegrade}
            disabled={finalized || status === 'grading'}
            className="text-sm border border-gray-300 text-gray-700 px-3 py-1.5 rounded-lg hover:bg-gray-50 disabled:opacity-40 disabled:cursor-not-allowed"
            title={finalized ? 'Unfinalize first to re-grade' : 'Re-grade against current rubric'}
          >
            Re-grade
          </button>
          <Link
            to={`/scoresheet/${submissionId}`}
            className="text-sm bg-blue-600 text-white px-4 py-1.5 rounded-lg hover:bg-blue-700"
          >
            {finalized ? 'View scoresheet' : 'Finalize / Scoresheet'}
          </Link>
        </div>
      </div>

      {/* Compact header */}
      <div className="bg-white rounded-xl border border-gray-200 p-5">
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <h1 className="text-xl font-bold text-gray-900 truncate">{student_name}</h1>
            {student_id && (
              <p className="text-xs font-mono text-gray-500 mt-0.5">ID: {student_id}</p>
            )}
            {graded_at && (
              <p className="text-xs text-gray-400 mt-1">
                Graded {new Date(graded_at).toLocaleString()}
              </p>
            )}
          </div>
          {pct !== null && (
            <div className="text-right flex-shrink-0">
              <p className="text-3xl font-bold text-blue-700">{total_score}</p>
              <p className="text-sm text-gray-400">/ {max_score}</p>
              {credit_average != null && (
                <p className="text-xs text-gray-500 mt-1">
                  Credit average {credit_average} − P {professionalism_deduction ?? 0} − T {late_deduction ?? 0}
                </p>
              )}
            </div>
          )}
        </div>

        <label className="mt-3 inline-flex items-center gap-2 text-sm text-gray-700">
          <input
            type="checkbox"
            checked={!!late}
            disabled={finalized}
            onChange={(e) => handleLate(e.target.checked)}
          />
          Submitted late (−10 points)
        </label>

        {flagged && (
          <div className="mt-4 bg-red-50 border border-red-200 rounded-lg px-3 py-2 text-sm text-red-700">
            <span className="font-semibold">Flagged for review:</span> {flag_reason}
          </div>
        )}
      </div>

      {overrideMsg && (
        <div className="bg-green-50 border border-green-200 text-green-700 text-sm px-3 py-2 rounded-lg">
          {overrideMsg}
        </div>
      )}

      {/* Papers row: student left, solution right - both visible, no toggle */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <DocPane
          title={`${student_name} - submission`}
          src={`${API}/files/submission/${submissionId}${submitted_at ? `?t=${encodeURIComponent(submitted_at)}` : ''}`}
          heightClass="h-[55vh]"
        />
        <DocPane
          title="Solution set"
          src={`${API}/files/solution/${assignment_id}`}
          unavailable={/\.docx$/i.test(solutionPath)}
          heightClass="h-[55vh]"
        />
      </div>

      {/* Question breakdown - one question at a time */}
      <div>
        <h2 className="text-sm font-semibold text-gray-700 mb-3">Question Breakdown</h2>
        <ScoreBreakdown
          questionGrades={question_grades}
          rubricMap={rubricMap}
          onOverride={handleOverride}
          onFeedback={handleFeedback}
        />
      </div>
    </div>
  )
}
