#!/usr/bin/env bash
# Native (no-Docker) setup for macOS / Linux.
# Checks Python/Node versions, then installs backend + frontend dependencies.
set -euo pipefail

need_python="3.10"
need_node="20.16"

# True if $1 >= $2 (semantic version compare).
ver_ge() { [ "$(printf '%s\n%s' "$2" "$1" | sort -V | head -1)" = "$2" ]; }

echo "=== AutoGrader native setup (no Docker) ==="

# --- Python ---
command -v python3 >/dev/null || {
  echo "[ERROR] Python 3 not found. Install ${need_python}+ from https://www.python.org/downloads/"; exit 1; }
py=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')
ver_ge "$py" "$need_python" || { echo "[ERROR] Python $py is too old; need ${need_python}+"; exit 1; }
echo "Python $py OK"

# --- Node ---
command -v node >/dev/null || {
  echo "[ERROR] Node not found. Install ${need_node}+ from https://nodejs.org (or use nvm)"; exit 1; }
node_v=$(node -p 'process.versions.node')
ver_ge "$node_v" "$need_node" || { echo "[ERROR] Node $node_v is too old; need ${need_node}+"; exit 1; }
echo "Node $node_v OK"

# --- Poppler (pdf2image) ---
command -v pdftoppm >/dev/null || {
  echo "[WARN] poppler not found — PDF rendering will fail. Install it:"
  echo "         macOS: brew install poppler   |   Linux: sudo apt install poppler-utils"; }

echo "Creating virtual environment + installing backend dependencies..."
python3 -m venv .venv
./.venv/bin/python -m pip install --upgrade pip
./.venv/bin/pip install -r backend/requirements.txt

echo "Installing frontend dependencies..."
( cd frontend && npm install )

echo "Installing root dev launcher..."
npm install

echo
echo "=== Setup complete. ==="
echo "Next: cp .env.example .env   (then paste your ANTHROPIC_API_KEY)"
echo "Then: npm run dev            (open http://localhost:5173)"
