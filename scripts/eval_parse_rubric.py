"""Parse one homework's solution set with the pipeline's parser and save the rubric
exactly as the model returned it (no TA edits), for the eval harness.

    python -m scripts.eval_parse_rubric HW3 --variant A_baseline --no-text-layer
    python -m scripts.eval_parse_rubric HW3 --variant B_sheet --no-text-layer --problem-sheet

Writes evals/<HW>/rubric_<variant>.json and evals/<HW>/rubric_<variant>.meta.json
(run id, models, token and cost totals). Every model call is traced to
traces/<run_id>/events.jsonl.
"""
import argparse
import asyncio
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.config import settings  # noqa: E402
from backend.services.solution_parser import (  # noqa: E402
    _pdf_page_texts, expected_keys_from_text, parse_solution_set)
from backend.services.tracing import trace_context  # noqa: E402


def _summarize(run_id: str) -> dict:
    path = os.path.join(settings.trace_dir, run_id, "events.jsonl")
    calls, cost, usage = 0, 0.0, {}
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            e = json.loads(line)
            if e["event"] != "llm_call":
                continue
            calls += 1
            cost += e.get("cost_usd") or 0.0
            for k, v in (e.get("usage") or {}).items():
                usage[k] = usage.get(k, 0) + v
    return {"llm_calls": calls, "cost_usd": round(cost, 6), "usage": usage}


def _key_check(run_id: str) -> dict | None:
    path = os.path.join(settings.trace_dir, run_id, "events.jsonl")
    if not os.path.exists(path):
        return None
    for line in open(path, encoding="utf-8"):
        e = json.loads(line)
        if e["event"] == "key_check":
            return {k: e[k] for k in ("expected_keys", "missing", "extra")}
    return None


def _offline_key_check(solution: str, rubric: list[dict]) -> dict:
    """Same check as the parser's key_check, computed locally from the text layer
    when the text layer was not sent to the model."""
    expected = expected_keys_from_text(_pdf_page_texts(solution))
    returned = [i["question_key"] for i in rubric]
    return {"expected_keys": expected,
            "missing": [k for k in expected if k not in returned],
            "extra": [k for k in returned if k not in expected],
            "offline": True}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("hw", help="Homework name, e.g. HW3")
    ap.add_argument("--variant", required=True, help="Label for this rubric, e.g. A_baseline")
    ap.add_argument("--no-text-layer", action="store_true",
                    help="Send page images only (the A baseline)")
    ap.add_argument("--problem-sheet", action="store_true",
                    help="Also send problem_sets/<HW>.pdf")
    args = ap.parse_args()
    sheet = os.path.join("problem_sets", f"{args.hw}.pdf") if args.problem_sheet else None

    solution = os.path.join("solution_sets", f"{args.hw}.pdf")
    out_dir = os.path.join("evals", args.hw)
    os.makedirs(out_dir, exist_ok=True)
    run_id = f"{args.hw}-parse-{args.variant}-{datetime.now():%Y%m%d-%H%M%S}"

    with trace_context(run_id=run_id):
        rubric = await parse_solution_set(solution, problem_sheet_path=sheet,
                                          text_layer=not args.no_text_layer)

    rubric_path = os.path.join(out_dir, f"rubric_{args.variant}.json")
    with open(rubric_path, "w", encoding="utf-8") as f:
        json.dump(rubric, f, indent=2, ensure_ascii=False)

    meta = {
        "hw": args.hw,
        "variant": args.variant,
        "run_id": run_id,
        "solution_set": solution,
        "problem_sheet": sheet,
        "text_layer": not args.no_text_layer,
        "parse_model": settings.ocr_model,
        "parse_effort": settings.ocr_effort,
        "items": len(rubric),
        "keys": [i["question_key"] for i in rubric],
        **_summarize(run_id),
        "key_check": _key_check(run_id) or _offline_key_check(solution, rubric),
    }
    with open(os.path.join(out_dir, f"rubric_{args.variant}.meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)

    print(json.dumps(meta, indent=2))
    print(f"Rubric: {rubric_path}")


if __name__ == "__main__":
    asyncio.run(main())
