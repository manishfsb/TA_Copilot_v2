"""
Parse a solution set PDF or docx into a structured rubric using Claude Vision.

The solution set is sent page-by-page to Claude, which extracts every problem
and sub-part into a structured JSON format. This handles arbitrary formatting,
mixed equation/table/diagram content, and labeling conventions like
"Problem 1", "Ang and Tang problem 2.1", etc.

Point values are NOT extracted here - they are assigned by the TA in the UI.
"""

import anthropic
import base64
import copy
import json
import pdf2image
import numpy as np
from pathlib import Path
from PIL import Image
import io
import re
import fitz  # pymupdf: text layer and problem-sheet pages
from backend.config import settings
from backend.services.llm import response_text
from backend.services.tracing import prompt_hash, record, traced_create

client = anthropic.Anthropic(api_key=settings.anthropic_api_key)

PARSE_PROMPT = """You are parsing a university statistics course solution set.
Extract EVERY problem and sub-part from these pages into a structured JSON rubric.

For each gradeable item output an object with:
- "question_key": unique string identifier combining problem and sub-part, e.g. "1", "1a", "1b", "AT2.1a", "AT2.4c"
- "problem_label": the problem label as written, e.g. "Problem 1", "Ang and Tang 2.1"
- "sub_part": the sub-part letter if present ("a", "b", "c", ...), or null for top-level answers
- "correct_answer": the full answer text. For equations use plain text with symbols (e.g. x_bar = 16, s^2 = 50.25). For set answers write them out. For table answers summarize the key values.
- "answer_type": one of "numerical" | "explanation" | "table" | "set" | "diagram" | "mixed"
- "gradeable": false ONLY if the answer is purely a hand-drawn diagram with no extractable text/numbers. true for everything else.
- "final_values": the final numerical answer(s) this part asks for, as written in the solution (e.g. [7.09]). If the part asks for several results (e.g. a mode and a mean), list each one. Write a percentage as its decimal (11.5% → 0.115). Only final results, never intermediate steps. Empty list if the answer is not numerical.
- "intermediate_values": key numbers the solution computes on the way to the final answer, which show the method was followed (e.g. a solved parameter, a z-score, a probability that is combined later). Never include numbers given in the problem statement (data, parameters, probabilities stated in "Given"), and never repeat final_values. Empty list if there are none.

Rules:
- A "sub-part" means a part EXPLICITLY labelled with (a), (b), (c), (d) in the solution set. Different calculation steps within ONE problem (e.g. mean → variance → std dev) are NOT sub-parts. They are intermediate steps of a single answer. Combine them into one object.
- If a problem has explicit sub-parts (a), (b), (c), create a SEPARATE object for EACH sub-part.
- Even if a sub-part's answer is purely a diagram with no text, INCLUDE IT. Write the correct_answer as a description of what the diagram should show (e.g. "Sketch of sample space: rectangle with V on x-axis from 0 to ∞, θ on y-axis from 0° to 90°").
- If a problem has no sub-parts, create ONE object for the whole problem - even if it contains multiple equations or computations.
- Do NOT create a parent object for a problem that has sub-parts - only leaf-level items.
- NEVER output two items with the same question_key. NEVER output two items with the same problem_label AND sub_part combination. If you're tempted to, combine them into one.
- Diagram-only sub-parts should still appear in the rubric with answer_type="diagram" and gradeable=true. Describe what the diagram represents in correct_answer so the TA can verify against the student's drawing.
- Be generous with correct_answer - include all relevant content, not just the final number.
- Preserve mathematical relationships exactly as in the solution (e.g. "A = E_1 ∩ E_3", not "A = E_1 ∩ E_2"). Double-check intersections, unions, and subscripts.
- Preserve mathematical equations (e.g. "x_bar = sum(xi)/n = 144/9 = 16").

VERIFICATION STEP before returning JSON:
1. Did you create one object per sub-part labelled (a), (b), (c), (d)? Count them.
2. For diagram-heavy problems like sample space sketches, did you include EVERY sub-part even if the answer is a sketch?
3. Are the subscripts and set operations (∩, ∪) accurate? E.g. "A = E_1 ∩ E_3" vs "A = E_1 ∩ E_2" are different answers.

Return ONLY a valid JSON array. No markdown, no explanation."""


TEXT_LAYER_NOTE = """
Each solution page image above is followed by that page's text layer, extracted from the PDF.
Use the text layer for STRUCTURE: problem headings, sub-part letters and "only" limits are reliable there.
Its equations are often garbled (symbols replaced, fractions and exponents flattened, and some
equations missing because they are stored as images). Read every equation, number and drawing
from the page IMAGE, never from the text layer."""

PROBLEM_SHEET_NOTE = """
The PROBLEM SHEET at the start lists the problems assigned in this homework and any limits such as
"(a) and (b) only". Include only assigned problems and parts; skip any part the sheet excludes even
if the solution set answers it."""


def _pdf_page_texts(pdf_path: str) -> list[str]:
    with fitz.open(pdf_path) as doc:
        return [page.get_text() for page in doc]


def _problem_sheet_content(sheet_path: str) -> list[dict]:
    """Problem sheet as text. A page with images or almost no text (a scanned
    textbook problem) is sent as an image too, since its text layer is incomplete."""
    content = [{"type": "text", "text": "=== PROBLEM SHEET ==="}]
    with fitz.open(sheet_path) as doc:
        for i, page in enumerate(doc):
            text = page.get_text().strip()
            content.append({"type": "text",
                            "text": f"--- Problem sheet page {i + 1} text ---\n{text or '(no text)'}"})
            if page.get_images() or len(text) < 40:
                png = page.get_pixmap(dpi=150).tobytes("png")
                content.append({"type": "image", "source": {
                    "type": "base64", "media_type": "image/png",
                    "data": base64.standard_b64encode(png).decode()}})
    content.append({"type": "text", "text": "=== SOLUTION SET ==="})
    return content


# Headings seen in the solution sets: "Ang and Tang problem 3.41 (a) and (b) only",
# "Problem 4", and HW7's bare "R1". HW8's bare "8.4" headings are not recognized.
_HEADING = re.compile(
    r"^(?:(?P<at>Ang\s+and\s+Tang\s+problem\s+(?P<at_num>\d+\.\d+))"
    r"|(?:Problem\s+(?P<p_num>\d+))"
    r"|(?P<r>R\d+))\b(?P<rest>.*)$", re.IGNORECASE)
_PART = re.compile(r"^\(?([a-h])[).](?:\s|$)")
_LIMIT_PARTS = re.compile(r"\(([a-h])\)")


def expected_keys_from_text(page_texts: list[str]) -> list[str]:
    """Rubric keys the text layer implies: one per sub-part, or one per problem
    without sub-parts, with "only" limits applied. A heuristic for checking the
    model's output, not a source of truth."""
    problems: list[tuple[str, list[str], set[str] | None]] = []
    for text in page_texts:
        for line in text.splitlines():
            line = line.strip()
            m = _HEADING.match(line)
            if m:
                base = (f"AT{m.group('at_num')}" if m.group("at") else
                        m.group("p_num") if m.group("p_num") else m.group("r").upper())
                rest = m.group("rest") or ""
                # "(a) and (b) only", or just "(a)" after the number: only those parts
                limit = set(_LIMIT_PARTS.findall(rest)) or None
                problems.append((base, [], limit))
                continue
            p = _PART.match(line)
            if p and problems:
                letter = p.group(1)
                parts = problems[-1][1]
                # Parts run in order; a letter out of sequence is most likely list text
                if letter not in parts and (not parts or ord(letter) == ord(parts[-1]) + 1
                                            or (letter == "a" and not parts)):
                    parts.append(letter)
    keys = []
    for base, parts, limit in problems:
        parts = [p for p in parts if limit is None or p in limit]
        if not parts and limit:  # "4.3 (a) only" with no part label inside: still part (a)
            parts = sorted(limit)
        keys.extend(f"{base}{p}" for p in parts) if parts else keys.append(base)
    return keys


def _pdf_to_png_bytes(pdf_path: str) -> list[bytes]:
    pages = pdf2image.convert_from_path(pdf_path, dpi=150)
    result = []
    for page in pages:
        buf = io.BytesIO()
        page.save(buf, format="PNG")
        result.append(buf.getvalue())
    return result


def _docx_to_png_bytes(docx_path: str) -> list[bytes]:
    """Convert docx to images via PDF intermediate using LibreOffice if available, else extract text only."""
    import subprocess, tempfile, os
    with tempfile.TemporaryDirectory() as tmpdir:
        result = subprocess.run(
            ["libreoffice", "--headless", "--convert-to", "pdf", "--outdir", tmpdir, docx_path],
            capture_output=True
        )
        pdf_name = Path(docx_path).stem + ".pdf"
        pdf_path = os.path.join(tmpdir, pdf_name)
        if result.returncode == 0 and os.path.exists(pdf_path):
            return _pdf_to_png_bytes(pdf_path)
    # Fallback: extract plain text from docx and send as a single text block
    return []


def _build_vision_content(page_bytes_list: list[bytes],
                          page_texts: list[str] | None = None,
                          sheet_content: list[dict] | None = None) -> list[dict]:
    content = list(sheet_content or [])
    for i, page_bytes in enumerate(page_bytes_list):
        b64 = base64.standard_b64encode(page_bytes).decode()
        content.append({"type": "text", "text": f"--- Page {i + 1} ---"})
        content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": "image/png", "data": b64}
        })
        if page_texts is not None and i < len(page_texts):
            content.append({"type": "text",
                            "text": f"--- Page {i + 1} text layer ---\n{page_texts[i].strip() or '(no text)'}"})
    prompt = PARSE_PROMPT
    if page_texts is not None:
        prompt += "\n" + TEXT_LAYER_NOTE
    if sheet_content:
        prompt += "\n" + PROBLEM_SHEET_NOTE
    content.append({"type": "text", "text": prompt})
    return content


def _fallback_docx_text_parse(docx_path: str) -> list[dict]:
    """Plain text extraction from docx when LibreOffice is not available."""
    from docx import Document
    import re

    doc = Document(docx_path)
    full_text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())

    response = traced_create(
        client, "parse_text_fallback", prompt_version=prompt_hash(PARSE_PROMPT),
        model=settings.ocr_model,
        max_tokens=16000,
        output_config={"effort": settings.ocr_effort},
        messages=[{
            "role": "user",
            "content": f"Here is the text of a statistics solution set:\n\n{full_text}\n\n{PARSE_PROMPT}"
        }]
    )
    return _parse_response(response_text(response))


def _dedupe_rubric(items: list[dict]) -> list[dict]:
    """
    Safety net: if Claude returns multiple rubric items with the same logical
    identity (question_key OR (problem_label + sub_part)), merge them.

    The bug being defended against: Claude sometimes splits a multi-step
    answer (e.g. mean → variance → std dev for Problem 1) into separate
    items even though Problem 1 has no sub-parts. Without dedup, each
    "phantom sub-part" gets its own grading row and inflates the max score.
    """
    by_key: dict[str, dict] = {}
    by_label_sub: dict[tuple, dict] = {}

    for item in items:
        key = str(item["question_key"]).strip()
        label_sub = (str(item.get("problem_label", "")).strip(), item.get("sub_part") or "")

        if key in by_key:
            _merge_rubric_items(by_key[key], item)
            continue
        if label_sub in by_label_sub:
            _merge_rubric_items(by_label_sub[label_sub], item)
            continue

        by_key[key] = item
        by_label_sub[label_sub] = item

    return list(by_key.values())


def _merge_rubric_items(target: dict, extra: dict) -> None:
    """Concatenate correct_answer and merge the value lists from a duplicate item."""
    if extra.get("correct_answer") and extra["correct_answer"] not in target.get("correct_answer", ""):
        target["correct_answer"] = (target.get("correct_answer", "") + "\n" + extra["correct_answer"]).strip()
    for field in ("final_values", "intermediate_values"):
        merged = (target.get(field) or []) + (extra.get(field) or [])
        target[field] = list(dict.fromkeys(merged))   # de-duped, order preserved


def _parse_response(raw: str) -> list[dict]:
    raw = raw.strip()
    if raw.startswith("```"):
        parts = raw.split("```")
        raw = parts[1]
        if raw.startswith("json"):
            raw = raw[4:]
    try:
        items = json.loads(raw.strip())
        # Validate required fields
        valid, dropped = [], []
        for item in items:
            if "question_key" in item and "correct_answer" in item:
                item.setdefault("sub_part", None)
                item.setdefault("answer_type", "mixed")
                item.setdefault("gradeable", True)
                item.setdefault("final_values", [])
                item.setdefault("intermediate_values", [])
                item.setdefault("problem_label", item["question_key"])
                valid.append(item)
            else:
                dropped.append(item)
        raw_items = copy.deepcopy(valid)
        deduped = _dedupe_rubric(valid)
        record("rubric_parsed", raw_items=raw_items, dropped_items=dropped,
               merged_duplicates=len(raw_items) - len(deduped),
               keys=[i["question_key"] for i in deduped])
        return deduped
    except (json.JSONDecodeError, TypeError) as e:
        record("rubric_parsed", raw_items=[], parse_error=f"{type(e).__name__}: {e}")
        return []


async def parse_solution_set(file_path: str, problem_sheet_path: str | None = None,
                             text_layer: bool = True) -> list[dict]:
    """
    Main entry point. Accepts PDF or docx. Returns list of rubric item dicts.
    Point values (max_score) are not set here - they default to 0 for TA to fill in.

    text_layer: for a PDF, send each page's extracted text after its image, and
    compare the returned keys with the keys the text implies (traced as key_check).
    problem_sheet_path: the homework's problem sheet PDF, sent first so the model
    knows which problems and parts are assigned.
    """
    path = Path(file_path)
    suffix = path.suffix.lower()

    if suffix == ".pdf":
        page_bytes = _pdf_to_png_bytes(file_path)
    elif suffix == ".docx":
        page_bytes = _docx_to_png_bytes(file_path)
    else:
        raise ValueError(f"Unsupported solution set format: {suffix}")

    if not page_bytes:
        # Fallback for docx without LibreOffice
        return _fallback_docx_text_parse(file_path)

    page_texts = _pdf_page_texts(file_path) if (text_layer and suffix == ".pdf") else None
    sheet = _problem_sheet_content(problem_sheet_path) if problem_sheet_path else None
    content = _build_vision_content(page_bytes, page_texts, sheet)
    response = traced_create(
        client, "parse",
        prompt_version=prompt_hash(PARSE_PROMPT,
                                   TEXT_LAYER_NOTE if page_texts is not None else "",
                                   PROBLEM_SHEET_NOTE if sheet else ""),
        model=settings.ocr_model,
        max_tokens=16000,
        output_config={"effort": settings.ocr_effort},
        messages=[{"role": "user", "content": content}]
    )
    items = _parse_response(response_text(response))

    for item in items:
        item["max_score"] = 100.0

    if page_texts is not None:
        expected = expected_keys_from_text(page_texts)
        returned = [i["question_key"] for i in items]
        record("key_check", expected_keys=expected, returned_keys=returned,
               missing=[k for k in expected if k not in returned],
               extra=[k for k in returned if k not in expected])

    return items
