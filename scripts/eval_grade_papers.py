"""Phase 3: grade eval student papers with the app's own pipeline, one rubric at a time.

    python -m scripts.eval_grade_papers HW3 --ocr                     # OCR each paper once
    python -m scripts.eval_grade_papers HW3 --rubric C_opus --tag r1  # grade all papers
    python -m scripts.eval_grade_papers HW3 --summary                 # grades/SUMMARY.md + TA sheet

    # Another OCR version, kept beside the first for comparison:
    python -m scripts.eval_grade_papers HW3 --ocr --ocr-dir ocr_lines
    python -m scripts.eval_grade_papers HW3 --rubric C_opus --ocr-dir ocr_lines --tag lines_r1

OCR runs once per paper with the rubric keys and is cached in
evals/<HW>/<ocr-dir>/<paper>.json (default ocr-dir "ocr": the first OCR prompt, with
separate text and latex fields; "ocr_lines": one LaTeX string per handwritten line). Every rubric with the same gradeable keys reuses that
OCR, so grade differences between rubrics come from the rubric and the grader,
not from OCR noise. A rubric with different keys is refused (OCR is keyed).

Papers and the late flag come from eval_inputs/<HW>/papers/manifest.csv
(pseudonyms only; see scripts/pseudonymize_papers.py).

Writes evals/<HW>/grades/<rubric>[_<tag>]/<paper>.json: part levels, explanations,
problem scores, grade (credit average − P − T), flags, run_id, cost.
"""
import argparse
import csv
import json
import os
import sys
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.config import settings  # noqa: E402
from backend.services.grader import grade_submission  # noqa: E402
from backend.services.ocr import extract_text_from_pages  # noqa: E402
from backend.services.preprocessor import prepare_submission  # noqa: E402
from backend.services.scoring import compute_grade, problem_scores  # noqa: E402
from backend.services.tracing import record, trace_context  # noqa: E402

PRESENTATION_THRESHOLD = 0.60   # same as routers/upload.py


def gradeable_keys(rubric):
    return [i["question_key"] for i in rubric if i.get("gradeable", True)]


def run_cost(run_id):
    path = os.path.join(settings.trace_dir, run_id, "events.jsonl")
    calls, cost, models = 0, 0.0, {}
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            e = json.loads(line)
            if e["event"] == "llm_call":
                calls += 1
                cost += e.get("cost_usd") or 0.0
                m = e.get("model") or e.get("request", {}).get("model")
                models[m] = models.get(m, 0) + 1
    return {"llm_calls": calls, "cost_usd": round(cost, 6), "models": models}


def load_manifest(hw):
    path = os.path.join("eval_inputs", hw, "papers", "manifest.csv")
    return [{**r, "late": r["late"] == "True"} for r in csv.DictReader(open(path, encoding="utf-8"))]


def ocr_all(hw, keys, ocr_dir="ocr"):
    out_dir = os.path.join("evals", hw, ocr_dir)
    os.makedirs(out_dir, exist_ok=True)
    for paper in load_manifest(hw):
        pseudo = paper["pseudonym"]
        out = os.path.join(out_dir, f"{pseudo}.json")
        if os.path.exists(out):
            print(f"{pseudo}: OCR cached")
            continue
        # The first OCR run kept the plain name; later versions add the folder name
        run_id = f"{hw}-ocr-{pseudo}" if ocr_dir == "ocr" else f"{hw}-{ocr_dir}-{pseudo}"
        with trace_context(run_id=run_id, student_name=pseudo):
            pages = prepare_submission(os.path.join("eval_inputs", hw, "papers", paper["file"]))
            record("preprocess", pages=len(pages))
            import asyncio
            results = asyncio.run(extract_text_from_pages(pages, expected_keys=keys))
        json.dump({"paper": pseudo, "run_id": run_id, "ocr_dir": ocr_dir, "expected_keys": keys, "pages": len(pages),
                   "results": results, **run_cost(run_id)},
                  open(out, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
        print(f"{pseudo}: {len(pages)} pages, {len(results)} answers, ${run_cost(run_id)['cost_usd']:.4f}")


async def grade_all(hw, rubric_name, tag, ocr_dir="ocr"):
    rubric = json.load(open(os.path.join("evals", hw, f"rubric_{rubric_name}.json"), encoding="utf-8"))
    label = f"{rubric_name}_{tag}" if tag else rubric_name
    out_dir = os.path.join("evals", hw, "grades", label)
    os.makedirs(out_dir, exist_ok=True)
    keys = gradeable_keys(rubric)

    for paper in load_manifest(hw):
        pseudo = paper["pseudonym"]
        ocr = json.load(open(os.path.join("evals", hw, ocr_dir, f"{pseudo}.json"), encoding="utf-8"))
        if sorted(ocr["expected_keys"]) != sorted(keys):
            sys.exit(f"{label}: keys differ from the cached OCR's; not comparable. Stopping.")
        run_id = f"{hw}-grade-{label}-{pseudo}"
        with trace_context(run_id=run_id, student_name=pseudo):
            record("submission_start", rubric=rubric_name, late=paper["late"], ocr_run_id=ocr["run_id"])
            graded = await grade_submission([dict(r) for r in ocr["results"]], rubric)
            credit, late_ded, grade = compute_grade(graded, paper["late"])
            rated = [g.confidence for g in graded if g.confidence is not None]
            avg_conf = sum(rated) / len(rated) if rated else 1.0
            result = {
                "paper": pseudo, "rubric": rubric_name, "tag": tag, "run_id": run_id,
                "ocr_dir": ocr_dir, "ocr_run_id": ocr["run_id"],
                "late": paper["late"],
                "parts": {g.question_key: {"level": round(100 * g.score / g.max_score) if g.max_score else None,
                                           "flagged": g.flagged, "confidence": g.confidence,
                                           "explanation": g.explanation} for g in graded},
                "problem_scores": dict(problem_scores(graded)),
                "credit_average": credit, "late_deduction": late_ded, "grade": grade,
                "avg_confidence": round(avg_conf, 3),
                "presentation_flag": avg_conf < PRESENTATION_THRESHOLD,
                "flagged_parts": [g.question_key for g in graded if g.flagged],
            }
            record("submission_done", grade=grade, credit_average=credit,
                   part_levels={k: v["level"] for k, v in result["parts"].items()})
        result.update(run_cost(run_id))
        json.dump(result, open(os.path.join(out_dir, f"{pseudo}.json"), "w", encoding="utf-8"),
                  indent=2, ensure_ascii=False)
        print(f"{label} {pseudo}: grade {grade} (credit {credit}, T {late_ded}), "
              f"{len(result['flagged_parts'])} flagged, ${result['cost_usd']:.4f}")


def summarize(hw):
    """evals/<HW>/grades/SUMMARY.md, plus a blank TA sheet for Phase 4 if none exists."""
    base = os.path.join("evals", hw, "grades")
    runs = sorted(d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d)))
    papers = [p["pseudonym"] for p in load_manifest(hw)]
    data = {r: {p: json.load(open(os.path.join(base, r, f"{p}.json"), encoding="utf-8"))
                for p in papers if os.path.exists(os.path.join(base, r, f"{p}.json"))} for r in runs}
    groups = {}
    for r in runs:
        groups.setdefault(r.rsplit("_r", 1)[0] if "_r" in r else r, []).append(r)
    short = {r: r.replace("C_opus_", "C").replace("A_baseline_", "A").replace("B_sheet_", "B") for r in runs}

    lines = [f"# {hw} grades by rubric (Phase 3)", "",
             "Generated by `python -m scripts.eval_grade_papers " + hw + " --summary`. "
             "Same cached OCR for every rubric. C1–C3 grade with rubric C three times (grader noise); "
             "A1–A3 and B1–B3 are the three parser runs of each.", "",
             "## Grade (credit average − P − T)", "",
             "| Paper | Late | " + " | ".join(short[r] for r in runs) + " | Spread |",
             "|---|---|" + "---|" * (len(runs) + 1)]
    for p in papers:
        g = [data[r][p]["grade"] for r in runs if p in data[r]]
        late = next(iter(data[r][p]["late"] for r in runs if p in data[r]), False)
        lines.append(f"| {p} | {'yes' if late else ''} | " + " | ".join(
            f"{data[r][p]['grade']:g}" if p in data[r] else "" for r in runs)
            + f" | {max(g) - min(g):g} |")

    lines += ["", "## Part levels that differ between runs", "",
              "Only paper × part rows where any run gives a different level. Levels: 100/75/50/25/0.", "",
              "| Paper | Part | " + " | ".join(short[r] for r in runs) + " |",
              "|---|---|" + "---|" * len(runs)]
    keys = list(next(iter(data[runs[0]].values()))["parts"])
    same = 0
    for p in papers:
        for k in keys:
            lv = [data[r][p]["parts"].get(k, {}).get("level") if p in data[r] else None for r in runs]
            if len(set(lv)) > 1:
                lines.append(f"| {p} | {k} | " + " | ".join("" if x is None else str(x) for x in lv) + " |")
            else:
                same += 1
    lines += ["", f"{same} of {len(papers) * len(keys)} paper × part cells get the same level in every run.", ""]

    lines += ["## Part levels with rubric C (run 1)", "",
              "| Part | " + " | ".join(papers) + " |", "|---|" + "---|" * len(papers)]
    ref = next((r for r in runs if r.startswith("C_opus")), runs[0])
    for k in keys:
        lines.append(f"| {k} | " + " | ".join(str(data[ref][p]["parts"][k]["level"]) for p in papers) + " |")
    cost = sum(d.get("cost_usd", 0) for r in runs for d in data[r].values())
    lines += ["", f"Grading cost, all runs: ${cost:.2f}.", ""]
    open(os.path.join(base, "SUMMARY.md"), "w", encoding="utf-8").write("\n".join(lines))
    print(f"Wrote {os.path.join(base, 'SUMMARY.md')}")

    ta = os.path.join("eval_inputs", hw, "ta_grades.csv")
    if not os.path.exists(ta):
        with open(ta, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["paper", "part", "ta_level", "ta_note"])
            for p in papers:
                for k in keys:
                    w.writerow([p, k, "", ""])
        print(f"Wrote blank TA sheet {ta}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--summary", action="store_true", help="Write grades/SUMMARY.md")
    ap.add_argument("hw")
    ap.add_argument("--ocr", action="store_true", help="OCR every paper once (keys from --keys-from)")
    ap.add_argument("--keys-from", default="C_opus", help="Rubric whose keys the OCR uses")
    ap.add_argument("--rubric", help="Rubric variant to grade with, e.g. C_opus, A_baseline_r1")
    ap.add_argument("--tag", default="", help="Label for a repeat run, e.g. r2")
    ap.add_argument("--ocr-dir", default="ocr", help="OCR version folder under evals/<HW>/, e.g. ocr_lines")
    args = ap.parse_args()
    if args.summary:
        summarize(args.hw)
    elif args.ocr:
        rubric = json.load(open(os.path.join("evals", args.hw, f"rubric_{args.keys_from}.json")))
        ocr_all(args.hw, gradeable_keys(rubric), args.ocr_dir)
    elif args.rubric:
        import asyncio
        asyncio.run(grade_all(args.hw, args.rubric, args.tag, args.ocr_dir))
    else:
        ap.error("give --ocr, --rubric or --summary")


if __name__ == "__main__":
    main()
