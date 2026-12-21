"""Compare candidate rubrics (A and B, 3 runs each) with a reference rubric (C by default),
with no model calls, and write a markdown report grouped by HW.

    python -m scripts.eval_compare_rubrics            # vs C: writes evals/AB_vs_C.md
    python -m scripts.eval_compare_rubrics --ref D    # vs D: writes evals/AB_vs_D.md

Checks per reference item and run: key present, answer_type, final_values (the
grader's own numeric match), Requirement line, intermediate_values overlap.
correct_answer text is not compared here; that is the Sonnet-judge step.
"""
import json
import os
import re
import sys
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.services.math_equiv import _numbers_match, _parse_number  # noqa: E402

REFERENCES = {
    "C": ("C_opus", "rubric C (Opus), the reference since 2026-12-17; D's proposed changes not merged in"),
    "D": ("D_codex", "rubric D (Codex). Four D items carry an extra recomputed final the solution does not print "
          "(HW4 AT3.15b 0.178, HW6 AT4.15a 3.185, HW7 AT6.1c 79.746/90.254, HW8 AT8.4b 783.15); "
          "A or B lacking those is expected"),
}
VARIANTS = {"A": "A_baseline", "B": "B_sheet"}
RUNS = (1, 2, 3)
HWS = range(1, 9)


def canon(key: str) -> str:
    """Key with its prefix dropped, so 8.4a, P6a and AT8.4a compare as one item."""
    return re.sub(r"^(AT|P)", "", str(key).strip())


def nums(values) -> list[tuple[str, tuple | None]]:
    return [(str(v), _parse_number(str(v))) for v in values or []]


def unmatched(xs, ys) -> list[str]:
    """Values in xs with no numeric match in ys (unparseable values never match)."""
    return [raw for raw, x in xs
            if not (x and any(y and (_numbers_match(x, y) or _numbers_match(y, x)) for _, y in ys))]


def has_req(item) -> bool:
    return item["correct_answer"].lstrip().startswith("Requirement:")


def load(hw, name):
    path = os.path.join("evals", f"HW{hw}", f"rubric_{name}.json")
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else None


def compare_run(ref, run):
    """Per reference key: list of difference strings. Plus run-level key notes."""
    by_canon = {}
    for item in run:
        by_canon.setdefault(canon(item["question_key"]), item)
    ref_canon = {canon(i["question_key"]) for i in ref}
    diffs, stats = {}, {"items": 0, "present": 0, "type": 0, "finals": 0, "req": 0,
                        "inter_ref": 0, "inter_hit": 0, "inter_run": 0}
    fmt = []
    for r in ref:
        k = r["question_key"]
        stats["items"] += 1
        c = by_canon.get(canon(k))
        if c is None:
            diffs[k] = ["**missing**"]
            continue
        stats["present"] += 1
        if c["question_key"] != k:
            fmt.append(f"`{c['question_key']}`")
        d = []
        if c.get("answer_type") == r["answer_type"]:
            stats["type"] += 1
        else:
            d.append(f"type `{c.get('answer_type')}`")
        rf, cf = nums(r["final_values"]), nums(c.get("final_values"))
        miss, extra = unmatched(rf, cf), unmatched(cf, rf)
        if not miss and not extra:
            stats["finals"] += 1
        else:
            if miss:
                d.append("finals lack " + ", ".join(miss))
            if extra:
                d.append("finals add " + ", ".join(extra))
        if has_req(c) == has_req(r):
            stats["req"] += 1
        else:
            d.append("Requirement line " + ("added" if has_req(c) else "missing"))
        ri, ci = nums(r["intermediate_values"]), nums(c.get("intermediate_values"))
        stats["inter_ref"] += len(ri)
        stats["inter_run"] += len(ci)
        stats["inter_hit"] += len(ri) - len(unmatched(ri, ci))
        if d:
            diffs[k] = d
    extra_items = [f"`{i['question_key']}`" for i in run if canon(i["question_key"]) not in ref_canon]
    return diffs, stats, extra_items, fmt


def pct(a, b):
    return f"{100 * a / b:.0f}%" if b else "–"


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", choices=REFERENCES, default="C")
    R = ap.parse_args().ref
    ref_name, ref_desc = REFERENCES[R]
    out = os.path.join("evals", f"AB_vs_{R}.md")
    cols = [(v, r) for v in VARIANTS for r in RUNS]
    header = "| Item | " + " | ".join(f"{v}{r}" for v, r in cols) + " |"
    sep = "|---|" + "---|" * len(cols)
    totals = {v: {} for v in VARIANTS}
    sections = []

    for hw in HWS:
        ref = load(hw, ref_name)
        results = {}
        for v, r in cols:
            run = load(hw, f"{VARIANTS[v]}_r{r}")
            results[(v, r)] = compare_run(ref, run) if run is not None else None
            if results[(v, r)]:
                for s, n in results[(v, r)][1].items():
                    totals[v][s] = totals[v].get(s, 0) + n

        lines = [f"## HW{hw} ({len(ref)} items)", ""]
        keys_notes = []
        for v, r in cols:
            res = results[(v, r)]
            if res is None:
                keys_notes.append(f"- {v}{r}: run file missing")
                continue
            _, _, extra, fmt = res
            bits = []
            if extra:
                bits.append("extra items " + ", ".join(extra))
            if fmt:
                bits.append(f"key format differs on {len(fmt)} items (e.g. {fmt[0]})")
            if bits:
                keys_notes.append(f"- {v}{r}: " + "; ".join(bits))
        lines += [f"**Keys:** all runs match {R}." if not keys_notes else "**Keys:**", *keys_notes, ""]

        # A Requirement line that every run misses is the prompt gap: list it once, not per cell
        req_gap = [item["question_key"] for item in ref
                   if all(res and "Requirement line missing" in res[0].get(item["question_key"], [])
                          for res in results.values())]
        if req_gap:
            lines += [f"**Requirement lines all runs miss** ({len(req_gap)}): "
                      + ", ".join(req_gap), ""]

        rows = []
        for item in ref:
            k = item["question_key"]
            cells = []
            for col in cols:
                res = results[col]
                d = [] if res is None else [x for x in res[0].get(k, [])
                                            if not (k in req_gap and x == "Requirement line missing")]
                cells.append("" if res is None else "<br>".join(d) or "✓")
            if any(c != "✓" for c in cells):
                rows.append(f"| {k} | " + " | ".join(cells) + " |")
        if rows:
            lines += [f"**Items that differ from {R}** ({len(rows)} of {len(ref)}; ✓ = same as {R}):", "",
                      header, sep, *rows]
        else:
            lines.append(f"**Items:** every run matches {R} on type, finals and Requirement lines.")
        sections.append("\n".join(lines))

    summary = ["| Check | A (3 runs) | B (3 runs) |", "|---|---|---|"]
    for label, s, base in [("Item present", "present", "items"),
                           ("answer_type same", "type", "present"),
                           ("final_values same", "finals", "present"),
                           ("Requirement line same", "req", "present"),
                           (f"{R}'s intermediates found", "inter_hit", "inter_ref")]:
        summary.append(f"| {label} | " + " | ".join(
            pct(totals[v].get(s, 0), totals[v].get(base, 0)) for v in VARIANTS) + " |")
    summary.append(f"| Intermediates listed (run total vs {R} total ×3) | " + " | ".join(
        f"{totals[v].get('inter_run', 0)} vs {totals[v].get('inter_ref', 0)}" for v in VARIANTS) + " |")

    doc = f"""# A and B vs {R}, by HW

Generated by `scripts/eval_compare_rubrics.py` (no model calls). Reference: {ref_desc}. See `evals/STATUS.md`.

- **A** = Haiku parser, solution page images only. **B** = page images + problem sheet. Each ran 3 times (`A1`–`A3`, `B1`–`B3`).
- Keys are matched ignoring the prefix (`8.4a`, `P6a` and `AT8.4a` count as one item); prefix differences are listed under **Keys**.
- Finals use the grader's numeric match: rounding to the other value's significant figures, 10% cap.
- **Requirement lines:** the parser prompt has no rule for them yet (STATUS.md open issue), so A and B miss every one {R} has. Those cells measure the prompt gap, not reading errors.
- `correct_answer` text is **not** compared here; that is the Sonnet-judge step.

Cell codes:
- **missing**: no item for this key.
- **type `x`**: `answer_type` is x; {R}'s is different.
- **finals lack / add**: values {R} has that the run doesn't, and the reverse.
- **Requirement line added / missing**: compared with {R}.

## Summary (all HWs)

{chr(10).join(summary)}

"""
    doc += "\n\n".join(sections) + "\n"
    with open(out, "w", encoding="utf-8") as f:
        f.write(doc)
    print(f"Wrote {out}")
    print("\n".join(summary))


if __name__ == "__main__":
    main()
