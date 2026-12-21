@echo off
REM Native (no-Docker) setup for Windows.
REM Checks Python/Node, then installs backend + frontend dependencies.
setlocal

echo === AutoGrader native setup (Windows, no Docker) ===

REM --- locate Python (python or py launcher) ---
set "PY="
where python >nul 2>&1 && set "PY=python"
if not defined PY ( where py >nul 2>&1 && set "PY=py" )
if not defined PY (
  echo [ERROR] Python not found. Install Python 3.10+ from https://www.python.org/downloads/
  echo         During install, check "Add python.exe to PATH".
  exit /b 1
)
for /f "tokens=2" %%v in ('%PY% --version 2^>^&1') do echo Found Python %%v

REM --- locate Node ---
where node >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Node.js not found. Install Node 22, or at least 20.16, from https://nodejs.org/
  exit /b 1
)
for /f "delims=" %%v in ('node --version') do echo Found Node %%v

REM --- Poppler check (pdf2image needs pdftoppm on PATH) ---
where pdftoppm >nul 2>&1
if errorlevel 1 (
  echo [WARN] poppler not found on PATH - PDF rendering will fail until you install it.
  echo        See the README "Run natively" section for the no-admin install steps.
)

echo Creating virtual environment...
%PY% -m venv .venv || (echo [ERROR] venv creation failed. & exit /b 1)

echo Installing backend dependencies...
call .venv\Scripts\python.exe -m pip install --upgrade pip
call .venv\Scripts\pip.exe install -r backend\requirements.txt || (echo [ERROR] pip install failed. & exit /b 1)

echo Installing frontend dependencies...
pushd frontend
call npm install || (popd & echo [ERROR] npm install failed. & exit /b 1)
popd

echo.
echo === Setup complete. ===
echo Next: copy .env.example .env   (then paste your ANTHROPIC_API_KEY)
echo Then: run.bat                  (open http://localhost:5173)
endlocal
