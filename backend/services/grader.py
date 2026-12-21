import json
import anthropic
from backend.config import settings
from backend.services.llm import response_text
from backend.models.schemas import GradingResult
from backend.services.math_equiv import check_final_values, find_values_in_work
from backend.services.tracing import prompt_hash, record, trace_context, traced_create

client = anthropic.Anthropic(api_key=settings.anthropic_api_key)

# ---------------------------------------------------------------------------
# Instructor's homework grading rubric. Each part gets exactly one of five
# levels; problem scores, the credit average and the P/T deductions are
# computed in backend/services/scoring.py, not by the model.
# ---------------------------------------------------------------------------
SCORE_LEVELS = [100, 75, 50, 25, 0]

GRADING_SYSTEM_PROMPT = """You are grading one part of a student's handwritten statistics homework.

You will receive the solution for ONE question part and the text extracted from the student's paper for that part.

Give exactly one of these five scores (the instructor's rubric):
- 100: The final answer is correct, and the method is correct and well documented.
- 75: The final answer is wrong, but the method is basically correct and well documented.
- 50: The method is not shown (even if the final answer is correct), or the work has substantial errors.
- 25: The method is entirely wrong, but some small effort was made.
- 0: No work is shown.

How to apply the levels:
- The method is "documented" when the student writes the formula or setup and the key steps that lead to the answer. A correct final answer on its own is 50, not 100.
- Treat answers that differ only by rounding or by equivalent notation as correct.
- When the assignment lets students calculate in Excel, a written description of the reasoning and the equations used counts as documented method, even if the arithmetic itself is not shown.
- For explanation questions, the reasoning is the method: judge whether it is correct and clearly stated.
- For drawings (plots, histograms, sketches), the drawing is the final answer. Any table or calculation behind it is the method.
- If the extracted text says "(blank)" or contains nothing relevant to this part, the score is 0.

Write the explanation for the student: name the level and say specifically what was right and what was missing or wrong, in 1-3 sentences.
Set confidence (0.0-1.0) to reflect how sure you are, given how legible and complete the extracted text is."""


# Structured output: the API constrains the reply to this JSON shape, so the
# model can't put reasoning text before the verdict (Sonnet 5.5 sometimes did).
GRADING_SCHEMA = {
    "type": "object",
    "properties": {
        "score": {"type": "integer", "enum": SCORE_LEVELS},
        "explanation": {"type": "string"},
        "confidence": {"type": "number"},
    },
    "required": ["score", "explanation", "confidence"],
    "additionalProperties": False,
}


def _symbolic_hint(final_answer_matches: bool) -> str:
    if not final_answer_matches:
        return ""
    return ("\nNumeric check: the student's final number matches one of the key values. "
            "Still judge whether the method is shown and documented.")


def _final_values(rubric_item: dict) -> list:
    """Final answers for the numeric check. Rubrics parsed before the split have
    only key_values, which may also hold intermediate numbers."""
    if "final_values" in rubric_item:
        return rubric_item.get("final_values") or []
    return rubric_item.get("key_values") or []


def work_text(ocr_result: dict) -> str:
    """The student's work as one string: the LaTeX lines, or the older plain-text field."""
    if "lines" in ocr_result:
        return "\n".join(ocr_result["lines"])
    return ocr_result.get("text", "")


def work_latex(ocr_result: dict) -> str:
    """LaTeX for the numeric check, which reads the final answer from the last line."""
    if "lines" in ocr_result:
        return "\n".join(ocr_result["lines"])
    return ocr_result.get("latex", "")


def _student_work_block(ocr_result: dict) -> str:
    if "lines" in ocr_result:
        return ("STUDENT'S WORK (transcribed as LaTeX, one line per handwritten line, in order):\n"
                + (work_text(ocr_result) or "(no text extracted)"))
    latex = ocr_result.get("latex", "")
    return (f"STUDENT'S EXTRACTED ANSWER:\n{ocr_result.get('text', '(no text extracted)')}\n"
            + (f"Equations/LaTeX: {latex}" if latex else ""))


def _build_grading_prompt(rubric_item: dict, ocr_result: dict, final_answer_matches: bool = False) -> str:
    sub = f" ({rubric_item.get('sub_part')})" if rubric_item.get("sub_part") else ""
    finals = _final_values(rubric_item)
    # Older rubrics keep their original wording, so baseline runs see the same prompt.
    label = "Expected final answer(s)" if "final_values" in rubric_item else "Key numerical values expected"
    key_val_hint = f"\n{label}: {finals}" if finals else ""
    answer_type = rubric_item.get("answer_type", "mixed")

    return f"""Question: {rubric_item['problem_label']}{sub}
Answer type: {answer_type}{key_val_hint}

CORRECT ANSWER:
{rubric_item['correct_answer']}

{_student_work_block(ocr_result)}{_symbolic_hint(final_answer_matches)}

Grade this part with one of the five rubric levels."""


def _build_diagram_prompt(rubric_item: dict, ocr_result: dict) -> str:
    """Prompt for diagram questions - Claude Vision already saw the image during OCR.
    We grade based on what was extracted plus the low-confidence flag."""
    sub = f" ({rubric_item.get('sub_part')})" if rubric_item.get("sub_part") else ""
    return f"""Question: {rubric_item['problem_label']}{sub} [DIAGRAM ANSWER]

CORRECT ANSWER:
{rubric_item['correct_answer']}

WHAT THE STUDENT DREW (extracted from diagram):
{work_text(ocr_result) or '(diagram only - no text extracted)'}

This is a diagram/sketch question. Grade based on the extracted description of what the student drew.
If the extraction says "(diagram)" with no detail, set confidence=0.3 to flag for TA review.
Grade this part with one of the five rubric levels."""


def _to_level(score: float) -> int:
    """Snap a returned score to the nearest rubric level (safety net)."""
    return min(SCORE_LEVELS, key=lambda level: abs(level - score))


async def grade_question(ocr_result: dict, rubric_item: dict, use_escalation: bool = False) -> GradingResult:
    question_key = rubric_item["question_key"]
    max_score = float(rubric_item.get("max_score") or 100)
    ocr_confidence = float(ocr_result.get("confidence", 1.0))
    is_diagram = rubric_item.get("answer_type") == "diagram"
    is_gradeable = rubric_item.get("gradeable", True)

    # Truly ungradeble (marked manually ungradeble in rubric)
    if not is_gradeable:
        record("grade_result", level=None, score=0.0, flagged=True,
               flag_reasons=["rubric item marked not gradeable"])
        return GradingResult(
            question_key=question_key,
            problem_label=rubric_item.get("problem_label", question_key),
            sub_part=rubric_item.get("sub_part"),
            extracted_text=work_text(ocr_result),
            score=0.0,
            max_score=max_score,
            explanation="Requires manual grading - enter score above.",
            confidence=1.0,
            flagged=True,
            manually_graded=True
        )

    # The numeric check (free) only tells us the final answer matches. Under the
    # instructor's rubric a correct answer without documented method is 50, so this
    # is passed to the grader as a hint instead of awarding full credit directly.
    final_answer_matches = False
    extracted_latex = work_latex(ocr_result)
    final_values = _final_values(rubric_item)
    values_field = "final_values" if "final_values" in rubric_item else "key_values"
    if rubric_item.get("answer_type") not in ("numerical", "mixed"):
        record("numeric_check", skipped="answer_type is " + str(rubric_item.get("answer_type")))
    elif not final_values:
        record("numeric_check", skipped=f"rubric item has no {values_field}")
    elif not extracted_latex:
        record("numeric_check", skipped="OCR returned no LaTeX",
               values_field=values_field, final_values=final_values)
    else:
        check = check_final_values(extracted_latex, final_values)
        final_answer_matches = check["matched"]
        record("numeric_check", student_latex=extracted_latex, values_field=values_field,
               **check)

    # Intermediate values are traced only, not shown to the grader, until the TA's
    # grades show whether finding them tracks the 75 vs 50 calls.
    intermediates = rubric_item.get("intermediate_values") or []
    if intermediates:
        work = (work_text(ocr_result) if "lines" in ocr_result
                else "\n".join(filter(None, [ocr_result.get("text", ""), extracted_latex])))
        record("intermediate_check", intermediate_values=intermediates,
               **find_values_in_work(work, intermediates))

    # LLM grading - use diagram prompt for diagram-type answers
    # Diagrams always escalate to Sonnet for better spatial reasoning
    if is_diagram:
        model = settings.escalation_model
        prompt = _build_diagram_prompt(rubric_item, ocr_result)
        stage = "grade_diagram"
    else:
        model = settings.escalation_model if use_escalation else settings.grading_model
        prompt = _build_grading_prompt(rubric_item, ocr_result, final_answer_matches)
        stage = "grade_escalated" if use_escalation else "grade"

    # Prompt caching: the system prompt is identical for every grading call, so mark it
    # cacheable. It only takes effect above the model's minimum cacheable length.
    response = traced_create(
        client, stage,
        prompt_version=prompt_hash(GRADING_SYSTEM_PROMPT, stage),
        model=model,
        max_tokens=4096,  # room for thinking plus the short JSON verdict
        output_config={
            "effort": settings.grading_effort,
            "format": {"type": "json_schema", "schema": GRADING_SCHEMA},
        },
        system=[
            {
                "type": "text",
                "text": GRADING_SYSTEM_PROMPT,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        messages=[{"role": "user", "content": prompt}]
    )

    raw = response_text(response).strip()
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]

    try:
        result = json.loads(raw)
        level = _to_level(float(result["score"]))
        score = max_score * level / 100
        grading_conf = float(result.get("confidence", 1.0))
        combined_conf = min(ocr_confidence, grading_conf)

        # Diagrams always get flagged for TA spot-check regardless of confidence
        flagged = is_diagram or combined_conf < settings.confidence_threshold
        record("grade_result", level=level, score=score, max_score=max_score,
               ocr_confidence=ocr_confidence, grading_confidence=grading_conf,
               combined_confidence=combined_conf, flagged=flagged,
               flag_reasons=[r for r, on in (
                   ("diagram answer", is_diagram),
                   (f"confidence {combined_conf:.2f} below {settings.confidence_threshold}",
                    combined_conf < settings.confidence_threshold)) if on],
               numeric_hint=final_answer_matches, explanation=result["explanation"])

        return GradingResult(
            question_key=question_key,
            problem_label=rubric_item.get("problem_label", question_key),
            sub_part=rubric_item.get("sub_part"),
            extracted_text=work_text(ocr_result),
            score=score,
            max_score=max_score,
            explanation=result["explanation"],
            confidence=combined_conf,
            flagged=flagged,
            manually_graded=is_diagram
        )
    except (json.JSONDecodeError, KeyError) as e:
        record("grade_result", level=None, score=0.0, flagged=True,
               flag_reasons=["grading reply could not be parsed"],
               parse_error=f"{type(e).__name__}: {e}", raw_reply=raw)
        return GradingResult(
            question_key=question_key,
            problem_label=rubric_item.get("problem_label", question_key),
            sub_part=rubric_item.get("sub_part"),
            extracted_text=work_text(ocr_result),
            score=0.0,
            max_score=max_score,
            explanation="Grading failed - manual review required.",
            confidence=0.0,
            flagged=True
        )


def _merge_duplicate_ocr(ocr_results: list[dict]) -> list[dict]:
    """
    Safety net: if the OCR returns multiple entries with the same question_key
    (e.g. when a student's work for one problem spans multiple visual sections),
    merge them into a single entry. Without this, the same question gets graded
    multiple times and shows up duplicated in the breakdown UI.
    """
    merged: dict[str, dict] = {}
    for r in ocr_results:
        key = str(r.get("question_key", r.get("question_number", ""))).strip()
        if not key:
            continue
        if key not in merged:
            merged[key] = {
                "question_key": key,
                "text": r.get("text", ""),
                "latex": r.get("latex", ""),
                "confidence": float(r.get("confidence", 1.0)),
            }
            if "lines" in r:
                merged[key] = {"question_key": key, "lines": list(r["lines"]),
                               "confidence": float(r.get("confidence", 1.0))}
        else:
            # Concatenate text and latex, take the lowest confidence
            existing = merged[key]
            if "lines" in existing:
                existing["lines"] += r.get("lines") or []
                existing["confidence"] = min(existing["confidence"], float(r.get("confidence", 1.0)))
                continue
            existing["text"] = "\n".join(filter(None, [existing["text"], r.get("text", "")])).strip()
            existing["latex"] = " ".join(filter(None, [existing["latex"], r.get("latex", "")])).strip()
            existing["confidence"] = min(existing["confidence"], float(r.get("confidence", 1.0)))
    return list(merged.values())


async def grade_submission(
    ocr_results: list[dict],
    rubric: list[dict],
    on_question_start=None,    # async (question_key, problem_label) → None
) -> list[GradingResult]:
    """
    Grade each OCR-extracted answer against the rubric. Optionally calls
    on_question_start(key, label) before each question so callers can update
    a live progress field in the DB.
    """
    rubric_map = {item["question_key"]: item for item in rubric}
    graded = []

    # Collapse duplicates before grading - never grade the same key twice
    before = len(ocr_results)
    ocr_results = _merge_duplicate_ocr(ocr_results)
    rubric_keys = set(rubric_map)
    record("ocr_merged", merged_duplicates=before - len(ocr_results),
           keys_not_in_rubric=[str(r["question_key"]) for r in ocr_results
                               if str(r["question_key"]) not in rubric_keys])

    for ocr_result in ocr_results:
        q_key = str(ocr_result.get("question_key", ocr_result.get("question_number", "")))
        if q_key not in rubric_map:
            continue

        rubric_item = rubric_map[q_key]
        ocr_conf = float(ocr_result.get("confidence", 1.0))
        use_escalation = ocr_conf < settings.confidence_threshold
        is_diagram = rubric_item.get("answer_type") == "diagram"

        if on_question_start:
            sub = rubric_item.get("sub_part")
            display = rubric_item.get("problem_label", q_key)
            if sub:
                display = f"{display} ({sub})"
            await on_question_start(q_key, display)

        with trace_context(question_key=q_key):
            record("grade_route", ocr_confidence=ocr_conf,
                   threshold=settings.confidence_threshold,
                   gradeable=rubric_item.get("gradeable", True), is_diagram=is_diagram,
                   escalated=use_escalation or is_diagram,
                   reason=("diagram answer" if is_diagram
                           else f"OCR confidence {ocr_conf:.2f} below {settings.confidence_threshold}"
                           if use_escalation else "OCR confidence at or above threshold"),
                   ocr_text=ocr_result.get("text", ""), ocr_latex=ocr_result.get("latex", ""),
                   ocr_lines=ocr_result.get("lines"))
            result = await grade_question(ocr_result, rubric_item, use_escalation)
        graded.append(result)

    # Every gradeable part counts toward its problem's average. A part the OCR
    # returned nothing for scores 0 ("no work shown") and is flagged, since the
    # OCR may have missed work that is on the paper.
    graded_keys = {g.question_key for g in graded}
    for item in rubric:
        if item.get("gradeable", True) and item["question_key"] not in graded_keys:
            with trace_context(question_key=item["question_key"]):
                record("grade_result", level=0, score=0.0, flagged=True,
                       flag_reasons=["no OCR answer for this part"])
            graded.append(GradingResult(
                question_key=item["question_key"],
                problem_label=item.get("problem_label", item["question_key"]),
                sub_part=item.get("sub_part"),
                extracted_text="",
                score=0.0,
                max_score=float(item.get("max_score") or 100),
                explanation="No answer was found for this part, so it scores 0 (no work shown). "
                            "Check the paper in case the work is there but was missed.",
                confidence=None,
                flagged=True,
            ))

    return graded
