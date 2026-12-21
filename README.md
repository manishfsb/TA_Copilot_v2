# Copilot for Teaching Assistants  V2

An LLM-powered grading copilot for handwritten engineering homework. Built to offload the routine question scoring from TAs so they can spend their time only on the diagrams and low-confidence pages the system explicitly flags.

Originally built for 'Statistical Analysis of Engineering Systems' - a 40-student class with weekly handwritten assignments.

---

## Walkthrough

![TA Copilot walkthrough](./gifs/TA_Copilot_demo.gif)

The TA uploads a solution set, reviews the auto-extracted rubric, drops in student papers, and reviews the results. Flagged papers (low-confidence OCR or diagram answers) are surfaced at the top of the dashboard so they get attention first.

### Eval review

![Eval review walkthrough](./gifs/TA_Copilot_eval_demo.gif)

The Eval review page compares the pipeline's grades with the TA's hand grades. It shows the student's paper next to the OCR output, then breaks each question down: the expected answer, what the OCR read, the grader's explanation, and the grader's score beside the TA's. Parts where the two differ are marked in red, and a notes box records why. Student papers appear under pseudonyms.

---

## What it does

1. **Parses the solution set.** Drop a PDF or `.docx`; Claude Vision extracts each problem and sub-part into a structured rubric. The TA reviews and edits before grading starts.
2. **Preprocesses student papers.** OpenCV deskews, denoises, and adaptively binarizes each page so handwriting is legible to the model.
3. **OCRs handwriting.** Claude Haiku Vision extracts text per question, mapping every answer to the rubric's question keys. Low-confidence pages escalate to Sonnet.
4. **Grades against the instructor's rubric.** Claude gives each part one of five levels (100, 75, 50, 25, 0) based on whether the final answer is correct and the method is shown. SymPy checks symbolic answers and passes the result along as a hint. Each problem's parts are averaged and rounded up, problems are averaged, and professionalism (P) and late (T) deductions are subtracted.
5. **Flags edge cases for review.** Diagram answers, low-OCR submissions, and paper-wide presentation issues all surface in a "Needs Manual Review" section. The TA overrides scores, leaves per-question feedback, and finalizes.
6. **Exports for the gradebook.** Once finalized, scores roll up into a semester-wide gradebook with CSV download.

---

## Key features

- **Solution-set rubric caching** - re-uploading a solution set reuses the previously approved rubric instead of re-parsing.
- **Per-question confidence scoring** - every extracted answer has a confidence value; anything below threshold is flagged.
- **Presentation flag** - paper-wide low confidence (<0.60) flags the paper for review. No professionalism deduction is applied automatically (P = 0 for now).
- **Late detection** - Canvas `_late_` file names mark a submission late (10-point deduction for now); the TA can toggle it on the Results page.
- **Audit trail** - every score change (auto, override, regrade) is logged for grade-dispute traceability.
- **Finalize / unfinalize workflow** - locks the scoresheet once the TA confirms; re-openable if a student disputes.
- **Score distribution view** - per-assignment histogram so you can see class performance at a glance.

---

## Architecture

```
React (Vite + Tailwind, :5173)
  ├─ Dashboard, Upload wizard, Results, Scoresheet, Gradebook, EditRubric
  └─ Polls live grading progress; sticky PDF viewer with cache-busted iframe

FastAPI (:8000)
  ├─ /assignments - CRUD + rubric preview
  ├─ /upload      - student submission + background grading task
  ├─ /grades      - overrides, finalize, regrade, gradebook
  └─ /files       - serve PDFs/images inline

Services
  ├─ preprocessor.py    OpenCV deskew + denoise + binarize
  ├─ solution_parser.py Claude Vision → structured rubric
  ├─ ocr.py             Claude Haiku Vision on student pages
  ├─ math_equiv.py      SymPy symbolic equivalence (hint to the grader)
  ├─ grader.py          Claude grading on the instructor's five-level rubric
  └─ scoring.py         Grade = problem average − P − T

SQLite (autograder.db)
  assignments · submissions · question_grades · score_changes
```

A single asyncio semaphore serializes grading jobs end-to-end, eliminating API rate-limit risk under batch uploads and making progress visualization trivial - exactly 0 or 1 submission has status `grading` at any moment.

---

## Quick start

```bash
# One-time setup
source .venv/bin/activate
pip install -r backend/requirements.txt
cd frontend && npm install && cd ..
npm install                       # root: dev launcher

# Set your API key
cp .env.example .env              # then edit, add ANTHROPIC_API_KEY

# Run
npm run dev                       # backend on :8000, frontend on :5173
npm run stop                      # kill both
npm run backup                    # timestamped SQLite backup (keeps last 7)
```

Open http://localhost:5173.

---

## Run with Docker (for another TA)

The fastest way to hand this to someone else for testing — they need **only Docker** on their machine. Python, Node, and every package live inside the images, so there's nothing to install or version-match.

**Prerequisites:** [Docker Desktop](https://www.docker.com/products/docker-desktop/) (free for personal/education use; no account or paid plan needed to build and run locally).

```bash
git clone <repo-url>
cd AutoGrader_v2

cp .env.example .env          # then paste the ANTHROPIC_API_KEY (sent separately)

docker compose up --build     # builds both images and starts both servers
```

Open http://localhost:5173. To stop: `Ctrl+C`, or `docker compose down`.

- The database, uploaded papers, and solution sets persist in `./data`, `./uploads`, and `./solution_sets` on the host (all gitignored). Delete those folders for a clean slate.
- Each person running their own container gets a completely separate database — no data is shared between instances.

---

## Run natively (no Docker)

Use this when Docker isn't an option — e.g. a managed/work laptop where virtualization or WSL is blocked by IT. It runs Python and Node directly, with **no VM and no admin-only Windows features**.

**Prerequisites** (all installable without admin rights):

| Dependency | How to get it |
|---|---|
| **Python 3.10+** | [python.org](https://www.python.org/downloads/) — choose "Install for me only" and check **Add python.exe to PATH** |
| **Node 20.16+** (22 recommended) | [nodejs.org](https://nodejs.org/) |
| **Poppler** (required — PDF rendering) | **macOS:** `brew install poppler` · **Linux:** `sudo apt install poppler-utils` · **Windows:** download the latest release zip from [poppler-windows](https://github.com/oschwartz10612/poppler-windows/releases), extract it (e.g. `C:\Users\<you>\poppler`), then add the `...\Library\bin` folder to your **user** PATH (Settings → "Edit environment variables for your account" — no admin needed) |
| LibreOffice (optional) | Only improves `.docx` solution-set parsing; without it `.docx` falls back to text extraction and PDFs are unaffected |

**Windows:**

```bat
git clone <repo-url>
cd AutoGrader_v2
setup.bat
copy .env.example .env       :: then paste the ANTHROPIC_API_KEY
run.bat                      :: opens backend + frontend windows
```

**macOS / Linux:**

```bash
git clone <repo-url>
cd AutoGrader_v2
./setup.sh
cp .env.example .env         # then paste the ANTHROPIC_API_KEY
npm run dev
```

Open http://localhost:5173. The setup script checks your Python/Node versions and installs everything; data persists in `./autograder.db`, `./uploads`, and `./solution_sets`.

---

## Configuration

In `.env`:

| Variable | Default | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | - | Required |
| `OCR_MODEL` | `claude-haiku-5-5` | Vision OCR |
| `GRADING_MODEL` | `claude-haiku-5-5` | Bulk grading |
| `ESCALATION_MODEL` | `claude-sonnet-5-5` | Diagrams + low-confidence pages |
| `CONFIDENCE_THRESHOLD` | `0.75` | Below this, OCR escalates to Sonnet |
| `OCR_EFFORT` | `low` | Thinking effort for OCR and rubric parsing |
| `GRADING_EFFORT` | `medium` | Thinking effort for grading and escalation |

---

## Tech stack

**Backend** FastAPI · SQLAlchemy (async) · SQLite · OpenCV · SymPy · pdf2image · Anthropic Python SDK
**Frontend** React 18 · Vite · Tailwind · React Router
**Models** Claude Haiku 5.5 (OCR + bulk grading) · Claude Sonnet 5.5 (escalation)
