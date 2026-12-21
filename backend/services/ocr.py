import anthropic
import base64
import json
from backend.config import settings
from backend.services.llm import response_text
from backend.services.tracing import prompt_hash, record, traced_create

client = anthropic.Anthropic(api_key=settings.anthropic_api_key)

def _build_ocr_prompt(expected_keys: list[str]) -> str:
    keys_hint = ""
    if expected_keys:
        keys_hint = f"""
The rubric for this assignment has exactly these question keys (use them verbatim as question_key values):
{json.dumps(expected_keys)}

Map every answer you find to the closest matching key from that list.
For example, if you see "Problem 1" → question_key "1", "2.1 (a)" → question_key "AT2.1a", "3. (b)" → question_key "3b".
Only use keys from the list above.
"""

    return f"""You are an expert OCR system for handwritten university statistics assignments.

Transcribe all written answers from these pages.{keys_hint}

For each question or sub-part you find, output a JSON object with:
- "question_key": string matching the rubric key list above (e.g. "1", "3a", "AT2.1b")
- "lines": array of strings, one per line the student wrote, in the order they wrote them. Each string is that line in LaTeX, without $ delimiters.
- "confidence": float 0.0–1.0 reflecting how legible this section was (consider messy handwriting, smudges, ambiguous symbols)

Rules for "lines":
- One string per handwritten line. Never join two written lines into one string, and never split one written line into two.
- Order: top to bottom. If the student's work for one key is in two columns, finish the left column first. If it continues on a later page, keep the page order.
- Copy exactly what is written, including mistakes, crossed-out-but-legible steps the student kept, and the student's own wording. Do not fix errors, add steps, add words, or add integral limits, units or symbols the student did not write.
- Words go in \\text{{...}}, e.g. "\\text{{Normal distribution assumed}}".
- A boxed or circled answer goes in \\boxed{{...}}.
- A symbol or number you cannot read goes in as \\text{{[?]}} in its place. Add no comments of your own.
- Tables: one string per row, cells separated by \\quad.
- Fractions written stacked use \\frac{{a}}{{b}}; fractions written on one line with a slash keep the slash.

Rules for keys:
- Output EXACTLY ONE object per question_key from the rubric list. If the student's work for one question spans multiple sections or pages, put all of its lines in that one object, in order. Never produce two objects with the same question_key.
- For diagrams or sketches with no extractable numbers: set "lines" to ["\\text{{(diagram)}}"] and confidence to 1.0.
- Do NOT skip any question - if a question appears to be unanswered, still include it with "lines": ["\\text{{(blank)}}"].
- Numbers: copy exactly as written (e.g. "7.089", not "7.09").

Common statistics symbols to watch for:
- x̄ or x-bar → \\bar{{x}}  (sample mean)
- s², σ² → variance
- s, σ → standard deviation
- Σ → \\sum (summation)
- √ → \\sqrt{{}}
- μ → population mean
- ŷ → \\hat{{y}} (predicted value)
- Φ → \\Phi (standard normal CDF)
- Subscripts: xᵢ → x_i

Return ONLY a valid JSON array. No markdown, no explanation."""


async def extract_text_from_pages(
    page_bytes_list: list[bytes],
    expected_keys: list[str] | None = None
) -> list[dict]:
    """
    Send all pages to Claude Vision and extract structured question answers.
    Pass expected_keys from the rubric so the model labels answers consistently.

    Each answer is {"question_key", "lines", "confidence"}: "lines" holds one LaTeX
    string per handwritten line, in the order written. Earlier OCR output (still in
    evals/<HW>/ocr/) had a plain "text" field and a separate "latex" field instead;
    grader.py reads both formats.
    """
    image_content = []
    for i, page_bytes in enumerate(page_bytes_list):
        b64 = base64.standard_b64encode(page_bytes).decode("utf-8")
        image_content.append({"type": "text", "text": f"--- Page {i + 1} ---"})
        image_content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": "image/png", "data": b64}
        })

    image_content.append({
        "type": "text",
        "text": _build_ocr_prompt(expected_keys or [])
    })

    response = traced_create(
        client, "ocr", prompt_version=prompt_hash(_build_ocr_prompt([])),
        model=settings.ocr_model,
        max_tokens=16000,
        output_config={"effort": settings.ocr_effort},
        messages=[{"role": "user", "content": image_content}]
    )

    raw = response_text(response).strip()
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]

    try:
        results = json.loads(raw.strip())
        # Normalise field name: accept both question_key and legacy question_number
        for item in results:
            if "question_number" in item and "question_key" not in item:
                item["question_key"] = str(item.pop("question_number"))
            # One string per handwritten line; drop anything that isn't a non-empty string
            item["lines"] = [ln for ln in item.get("lines") or [] if isinstance(ln, str) and ln.strip()]
        record("ocr_parsed", items=results, expected_keys=expected_keys or [],
               missing_keys=[k for k in (expected_keys or [])
                             if k not in {str(r.get("question_key")) for r in results}])
        return results
    except (json.JSONDecodeError, TypeError) as e:
        record("ocr_parsed", items=[], parse_error=f"{type(e).__name__}: {e}")
        return []
