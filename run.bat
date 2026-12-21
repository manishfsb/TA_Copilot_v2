@echo off
REM Start the AutoGrader backend and frontend on Windows (no Docker).
REM Opens two terminal windows so you can see each server's logs.

if not exist ".venv\Scripts\activate.bat" (
  echo [ERROR] No virtual environment found. Run setup.bat first.
  exit /b 1
)

echo Starting backend and frontend...
start "AutoGrader backend" cmd /k ".venv\Scripts\activate.bat && uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000"
start "AutoGrader frontend" cmd /k "npm run dev --prefix frontend"

echo.
echo Two windows opened:
echo   - backend  -> http://localhost:8000
echo   - frontend -> http://localhost:5173   (open this one in your browser)
echo.
echo To stop: close both windows, or press Ctrl+C in each.
