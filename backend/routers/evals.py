"""
Read-only views of the eval harness for the Eval Review page: a student paper, its
OCR output, and each part's pipeline grade against the TA's.

Reads files the eval scripts write (all gitignored, pseudonymized):
  eval_inputs/<HW>/papers/<paper>.pdf           the paper
  eval_inputs/<HW>/ta_grades.csv, ta_totals.csv the TA's levels and grades
  evals/<HW>/<ocr_dir>/<paper>.json             OCR output, by version (shared by the runs using it)
  evals/<HW>/grades/<run>/<paper>.json          one grading run's result
  evals/<HW>/rubric_<rubric>.json               the rubric that run used
  traces/<run_id>/events.jsonl                  routing, numeric and intermediate checks

Writes one file: evals/<HW>/review_notes.json, the reviewer's notes per paper and part
(not per run: a note is about the paper, e.g. an OCR misread, whichever run shows it).

Security: HW, paper and run names are checked against fixed patterns and against the
directories that exist, never joined into a path unchecked.
"""
import csv
import json
import os
import re

from datetime import datetime

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from backend.config import settings

router = APIRouter(prefix="/evals", tags=["evals"])

EVALS = "evals"
INPUTS = "eval_inputs"
_HW = re.compile(r"^HW\d+$")
_PAPER = re.compile(r"^S\d+$")
_RUN = re.compile(r"^[A-Za-z0-9_]+$")
_PART = re.compile(r"^[A-Za-z0-9_.]+$")


def _hw_dir(hw: str) -> str:
    if not _HW.match(hw) or not os.path.isdir(os.path.join(EVALS, hw, "grades")):
        raise HTTPException(404, f"No graded eval for {hw}")
    return os.path.join(EVALS, hw)


def _runs(hw: str) -> list[str]:
    base = os.path.join(_hw_dir(hw), "grades")
    return sorted(d for d in os.listdir(base)
                  if _RUN.match(d) and os.path.isdir(os.path.join(base, d)))


def _papers(hw: str) -> list[str]:
    path = os.path.join(INPUTS, hw, "papers", "manifest.csv")
    if not os.path.exists(path):
        return []
    return [r["pseudonym"] for r in csv.DictReader(open(path, encoding="utf-8"))]


def _check_paper(hw: str, paper: str) -> None:
    if not _PAPER.match(paper) or paper not in _papers(hw):
        raise HTTPException(404, f"No paper {paper} in {hw}")


def _read_csv(path: str) -> list[dict]:
    return list(csv.DictReader(open(path, encoding="utf-8"))) if os.path.exists(path) else []


def _trace_details(run_id: str) -> dict[str, dict]:
    """Per question key: model used, routing reason, numeric and intermediate checks."""
    path = os.path.join(settings.trace_dir, run_id, "events.jsonl")
    out: dict[str, dict] = {}
    if not os.path.exists(path):
        return out
    for line in open(path, encoding="utf-8"):
        e = json.loads(line)
        key = e.get("question_key")
        if not key:
            continue
        d = out.setdefault(key, {})
        if e["event"] == "grade_route":
            d["route_reason"] = e.get("reason")
            d["escalated"] = e.get("escalated")
        elif e["event"] == "numeric_check":
            d["numeric_check"] = {k: e.get(k) for k in
                                  ("skipped", "final_answer", "student_value", "matched", "matched_key")
                                  if k in e}
        elif e["event"] == "intermediate_check":
            d["intermediate_check"] = {k: e.get(k) for k in ("found", "missing", "share_found")}
        elif e["event"] == "llm_call":
            d["model"] = e.get("model")
        elif e["event"] == "grade_result":
            d["grading_confidence"] = e.get("grading_confidence")
            d["flag_reasons"] = e.get("flag_reasons")
    return out


INSTRUCTOR_RUBRIC_PDF = os.path.join("problem_sets", "grading_rubric.pdf")


@router.get("/grading-rubric")
async def grading_rubric():
    """Whether the instructor's rubric PDF is on disk, so the page can link to it."""
    return {"instructor_pdf": os.path.exists(INSTRUCTOR_RUBRIC_PDF)}


@router.get("/grading-rubric/file")
async def grading_rubric_file():
    if not os.path.exists(INSTRUCTOR_RUBRIC_PDF):
        raise HTTPException(404, "problem_sets/grading_rubric.pdf not found")
    return FileResponse(INSTRUCTOR_RUBRIC_PDF, media_type="application/pdf",
                        headers={"Content-Disposition": 'inline; filename="grading_rubric.pdf"'})


def _notes_path(hw: str) -> str:
    return os.path.join(_hw_dir(hw), "review_notes.json")


def _load_notes(hw: str) -> dict:
    path = _notes_path(hw)
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}


class NoteIn(BaseModel):
    note: str


@router.put("/{hw}/paper/{paper}/note/{part}")
async def save_note(hw: str, paper: str, part: str, body: NoteIn):
    _check_paper(hw, paper)
    if not _PART.match(part):
        raise HTTPException(400, "Bad part key")
    notes = _load_notes(hw)
    text = body.note.strip()
    if text:
        notes.setdefault(paper, {})[part] = {"note": text, "updated": datetime.now().isoformat(timespec="seconds")}
    else:
        notes.get(paper, {}).pop(part, None)
    tmp = _notes_path(hw) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(notes, f, indent=2, ensure_ascii=False)
    os.replace(tmp, _notes_path(hw))   # atomic: a crash never leaves half a file
    return {"ok": True}


@router.get("")
async def list_evals():
    """HWs that have grading runs, with their papers and runs."""
    if not os.path.isdir(EVALS):
        return []
    out = []
    for hw in sorted(os.listdir(EVALS), key=lambda h: int(h[2:]) if _HW.match(h) else 0):
        if _HW.match(hw) and os.path.isdir(os.path.join(EVALS, hw, "grades")):
            out.append({"hw": hw, "papers": _papers(hw), "runs": _runs(hw),
                        "has_ta": bool(_read_csv(os.path.join(INPUTS, hw, "ta_grades.csv")))})
    return out


@router.get("/{hw}/paper/{paper}")
async def paper_review(hw: str, paper: str, run: str):
    hw_dir = _hw_dir(hw)
    _check_paper(hw, paper)
    if run not in _runs(hw):
        raise HTTPException(404, f"No run {run} in {hw}")

    graded = json.load(open(os.path.join(hw_dir, "grades", run, f"{paper}.json"), encoding="utf-8"))
    rubric_path = os.path.join(hw_dir, f"rubric_{graded['rubric']}.json")
    rubric = json.load(open(rubric_path, encoding="utf-8")) if os.path.exists(rubric_path) else []
    ocr_dir = graded.get("ocr_dir", "ocr")   # runs before OCR versions all used "ocr"
    if not _RUN.match(ocr_dir):
        raise HTTPException(500, f"Bad ocr_dir in {run}")
    ocr_path = os.path.join(hw_dir, ocr_dir, f"{paper}.json")
    ocr = json.load(open(ocr_path, encoding="utf-8")) if os.path.exists(ocr_path) else {"results": []}
    ocr_by_key = {str(r.get("question_key")): r for r in ocr["results"]}

    ta_levels = {r["part"]: r for r in _read_csv(os.path.join(INPUTS, hw, "ta_grades.csv"))
                 if r["paper"] == paper}
    ta_total = next((r for r in _read_csv(os.path.join(INPUTS, hw, "ta_totals.csv"))
                     if r["paper"] == paper), None)
    details = _trace_details(graded["run_id"])
    notes = _load_notes(hw).get(paper, {})

    parts = []
    for item in rubric:
        key = item["question_key"]
        g = graded["parts"].get(key, {})
        ta = ta_levels.get(key, {})
        parts.append({
            "question_key": key,
            "problem_label": item.get("problem_label", key),
            "sub_part": item.get("sub_part"),
            "rubric_item": item,
            "ocr": ocr_by_key.get(key),
            "level": g.get("level"),
            "flagged": g.get("flagged"),
            "confidence": g.get("confidence"),
            "explanation": g.get("explanation"),
            "ta_level": int(ta["ta_level"]) if ta.get("ta_level") else None,
            "ta_note": ta.get("ta_note") or None,
            "review_note": notes.get(key, {}).get("note", ""),
            **details.get(key, {}),
        })

    return {
        "hw": hw, "paper": paper, "run": run, "rubric": graded["rubric"], "run_id": graded["run_id"],
        "late": graded.get("late"),
        "grade": graded.get("grade"), "credit_average": graded.get("credit_average"),
        "late_deduction": graded.get("late_deduction"),
        "problem_scores": graded.get("problem_scores"),
        "ta_grade": float(ta_total["ta_grade"]) if ta_total and ta_total.get("ta_grade") else None,
        "ta_note": ta_total.get("ta_note") if ta_total else None,
        "ocr_meta": {k: ocr.get(k) for k in ("run_id", "ocr_dir", "pages", "cost_usd", "models")},
        "parts": parts,
    }


@router.get("/{hw}/paper/{paper}/file")
async def paper_file(hw: str, paper: str):
    _hw_dir(hw)
    _check_paper(hw, paper)
    path = os.path.join(INPUTS, hw, "papers", f"{paper}.pdf")
    if not os.path.exists(path):
        raise HTTPException(404, "Paper file missing on disk")
    return FileResponse(path, media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{paper}.pdf"',
                                 "Cache-Control": "no-store"})
