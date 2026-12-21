"""Remove the course/term header from solution set PDFs.

Finds the header by its text, not by a fixed position:
  1. the line on page 1 containing COURSE_TITLE (from .env)
  2. the line directly below it matching "{term} {year}", e.g. "Fall 2026"
Both lines are redacted (the text is removed from the file, not covered),
the Title/Author properties are cleared, and the result is checked.

Usage:
  .venv/bin/python scripts/redact_solution_sets.py            # dry run
  .venv/bin/python scripts/redact_solution_sets.py --write    # apply
  .venv/bin/python scripts/redact_solution_sets.py --dir problem_sets --write

Originals are copied to backups/<dir>_original/ before the first change.
"""
import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pymupdf
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
TERM_RE = re.compile(r"\b(Fall|Winter|Spring|Summer)\s+20\d\d\b")
ROW_TOLERANCE = 3.0  # points; spans this close vertically are one visual line


def visual_rows(page):
    """Group the page's text lines into visual rows, top to bottom."""
    lines = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = "".join(s["text"] for s in line["spans"]).strip()
            if text:
                lines.append((pymupdf.Rect(line["bbox"]), text))
    lines.sort(key=lambda l: (l[0].y0, l[0].x0))
    rows = []
    for rect, text in lines:
        if rows and abs(rows[-1]["rect"].y0 - rect.y0) <= ROW_TOLERANCE:
            rows[-1]["rect"] |= rect
            rows[-1]["text"] += " " + text
        else:
            rows.append({"rect": pymupdf.Rect(rect), "text": text})
    return rows


def find_header(page, course_title):
    """Return the course row and term row, or None if not both found."""
    rows = visual_rows(page)
    for i, row in enumerate(rows):
        if course_title in row["text"]:
            if i + 1 < len(rows) and TERM_RE.search(rows[i + 1]["text"]):
                return row, rows[i + 1]
            return None
    return None


def words(page):
    return [w[4] for w in page.get_text("words")]


def verify(path, course_title, expected_page1_words):
    """Return a list of problems found in the written file."""
    problems = []
    text = subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True, check=True).stdout
    if course_title in text:
        problems.append("course title still in text")
    if TERM_RE.search(text):
        problems.append("term still in text")
    doc = pymupdf.open(path)
    if any(doc.metadata.get(k) for k in ("title", "author", "subject", "keywords")):
        problems.append("document properties not cleared")
    if words(doc[0]) != expected_page1_words:
        problems.append("page 1 lost text outside the header")
    doc.close()
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="apply changes (default: dry run)")
    ap.add_argument("--dir", default="solution_sets",
                    help="folder of HW*.pdf files, relative to the repo root (default: solution_sets)")
    args = ap.parse_args()
    source = ROOT / args.dir
    backup_dir = ROOT / "backups" / f"{Path(args.dir).name}_original"
    if not source.is_dir():
        sys.exit(f"{source} is not a folder")

    course_title = (dotenv_values(ROOT / ".env").get("COURSE_TITLE") or "").strip()
    if not course_title:
        sys.exit("COURSE_TITLE is not set in .env")

    files = sorted(source.glob("HW*.pdf"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0))
    if args.write:
        backup_dir.mkdir(parents=True, exist_ok=True)

    skipped, failed, done = [], [], []
    for path in files:
        doc = pymupdf.open(path)
        page = doc[0]
        header = find_header(page, course_title)
        if header is None:
            print(f"{path.name}: SKIP, header not found")
            skipped.append(path.name)
            doc.close()
            continue

        course_row, term_row = header
        term = TERM_RE.search(term_row["text"]).group(0)
        print(f"{path.name}: page 1, course line at y={course_row['rect'].y0:.0f}, "
              f"term line '{term}' at y={term_row['rect'].y0:.0f}")
        if not args.write:
            doc.close()
            continue

        def in_header(w):
            center = pymupdf.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)
            return any(center in row["rect"] for row in header)
        expected = [w[4] for w in page.get_text("words") if not in_header(w)]

        backup = backup_dir / path.name
        if not backup.exists():  # never overwrite the first, untouched copy
            shutil.copy2(path, backup)

        for row in header:
            r = row["rect"]
            # shrink slightly so neighbouring lines are not touched
            page.add_redact_annot(pymupdf.Rect(r.x0, r.y0 + 1, r.x1, r.y1 - 1), fill=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
        doc.set_metadata({})
        doc.del_xml_metadata()

        tmp = path.with_suffix(".tmp.pdf")
        doc.save(tmp, garbage=4, deflate=True, clean=True)
        doc.close()

        problems = verify(tmp, course_title, expected)
        if problems:
            tmp.unlink()
            print(f"  FAIL: {', '.join(problems)}; original left unchanged")
            failed.append(path.name)
        else:
            tmp.replace(path)
            done.append(path.name)

    mode = "written" if args.write else "dry run, nothing written"
    print(f"\n{mode}: {len(done)} redacted, {len(skipped)} skipped, {len(failed)} failed")
    if skipped or failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
