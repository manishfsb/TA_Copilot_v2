"""Replace student names in eval paper file names with stable pseudonyms.

    python -m scripts.pseudonymize_papers HW3

For each paper in eval_inputs/<HW>/papers/ still named the LMS way
("{lastfirst}[_LATE]_{id}_{id}_{original}.pdf"):
  - gives the student a pseudonym (S01, S02, ...), reusing it if they were seen in
    an earlier HW, and appends the real name to eval_inputs/student_key.csv
  - renames the file to <pseudonym>.pdf
  - writes eval_inputs/<HW>/papers/manifest.csv (file, pseudonym, late), the only
    file the grading scripts read; it has no names

student_key.csv is the one place real names live. eval_inputs/ is gitignored.
Running it again skips papers already renamed.
"""
import csv
import os
import re
import sys
from datetime import date

KEY = os.path.join("eval_inputs", "student_key.csv")
KEY_FIELDS = ["pseudonym", "name_slug", "hw", "original_file", "added"]
LMS_NAME = re.compile(r"^(?P<slug>[a-z]+)(?P<late>_LATE)?_\d+_\d+_.+\.pdf$", re.IGNORECASE)
PSEUDONYM = re.compile(r"^S\d{2,}\.pdf$")


def main(hw: str):
    papers = os.path.join("eval_inputs", hw, "papers")
    manifest_path = os.path.join(papers, "manifest.csv")

    key = list(csv.DictReader(open(KEY, encoding="utf-8"))) if os.path.exists(KEY) else []
    by_slug = {row["name_slug"]: row["pseudonym"] for row in key}
    manifest = ({r["file"]: r for r in csv.DictReader(open(manifest_path, encoding="utf-8"))}
                if os.path.exists(manifest_path) else {})

    renamed, skipped = 0, []
    for name in sorted(os.listdir(papers)):
        m = LMS_NAME.match(name)
        if not m:
            if not PSEUDONYM.match(name) and name.lower().endswith(".pdf"):
                skipped.append(name)
            continue
        slug = m.group("slug").lower()
        pseudo = by_slug.get(slug)
        if pseudo is None:
            pseudo = f"S{len(set(by_slug.values())) + 1:02d}"
            by_slug[slug] = pseudo
        new = f"{pseudo}.pdf"
        if os.path.exists(os.path.join(papers, new)):
            sys.exit(f"{new} already exists in {papers}; two papers for one student? Stopping.")
        os.rename(os.path.join(papers, name), os.path.join(papers, new))
        key.append({"pseudonym": pseudo, "name_slug": slug, "hw": hw,
                    "original_file": name, "added": date.today().isoformat()})
        manifest[new] = {"file": new, "pseudonym": pseudo, "late": bool(m.group("late"))}
        renamed += 1

    with open(KEY, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=KEY_FIELDS)
        w.writeheader()
        w.writerows(key)
    with open(manifest_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["file", "pseudonym", "late"])
        w.writeheader()
        w.writerows(sorted(manifest.values(), key=lambda r: r["file"]))

    print(f"{hw}: renamed {renamed}, manifest has {len(manifest)} papers")
    if skipped:
        print("Not in the LMS name format, left as is:", *skipped, sep="\n  ")


if __name__ == "__main__":
    main(sys.argv[1])
