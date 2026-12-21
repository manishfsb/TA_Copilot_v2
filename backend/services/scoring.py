"""Assignment grade from part scores, following the instructor's rubric.

    problem score  C_i = average of its parts' scores, rounded up
    credit average C   = average of the problem scores (every problem weighs the same)
    grade              = C - P - T

P (professionalism) is 0 for now: see TODO.md. T (timeliness) is a flat
10 points when the submission is marked late, since we don't yet know how late.
"""
import math
from collections import OrderedDict

MAX_GRADE = 100.0
PROFESSIONALISM_DEDUCTION = 0.0
LATE_DEDUCTION = 10.0


def problem_scores(question_grades) -> "OrderedDict[str, float]":
    """Average each problem's parts (as a percent of the part's max), rounded up."""
    parts: "OrderedDict[str, list[float]]" = OrderedDict()
    for q in question_grades:
        label = q.problem_label or q.question_key
        max_score = q.max_score or 100.0
        parts.setdefault(label, []).append(100.0 * (q.score or 0.0) / max_score)
    # round(..., 6) keeps float noise like 75.00000000001 from rounding up to 76
    return OrderedDict((label, float(math.ceil(round(sum(s) / len(s), 6))))
                       for label, s in parts.items())


def compute_grade(question_grades, late: bool, professionalism_deduction: float = PROFESSIONALISM_DEDUCTION):
    """Return (credit_average, late_deduction, grade)."""
    problems = problem_scores(question_grades)
    credit_average = round(sum(problems.values()) / len(problems), 2) if problems else 0.0
    late_deduction = LATE_DEDUCTION if late else 0.0
    grade = round(credit_average - (professionalism_deduction or 0.0) - late_deduction, 2)
    return credit_average, late_deduction, grade


def apply_grade(submission, question_grades=None) -> None:
    """Recompute and store the grade on a Submission.

    Uses submission.question_grades unless the grades are passed in (as right
    after grading, before the new rows are loaded on the relationship).
    """
    grades = submission.question_grades if question_grades is None else question_grades
    credit_average, late_deduction, grade = compute_grade(
        grades, bool(submission.late), submission.professionalism_deduction)
    submission.credit_average = credit_average
    submission.late_deduction = late_deduction
    submission.total_score = grade
    submission.max_score = MAX_GRADE


def is_late_filename(filename: str) -> bool:
    """Canvas marks late submissions in bulk downloads with '_late_' / '_LATE_' in the file name."""
    return "_late_" in (filename or "").lower()
