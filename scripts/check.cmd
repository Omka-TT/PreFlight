@echo off
rem PreFlight: install dependencies and run all checks. Output goes to tmp\check.log
rem Usage (from the repository root):  scripts\check.cmd
setlocal
set "ROOT=%~dp0.."
set "LOG=%ROOT%\tmp\check.log"
set "SQL=%ROOT%\tmp\migrations.sql"
if not exist "%ROOT%\tmp" mkdir "%ROOT%\tmp"

set NO_COLOR=1
set FORCE_COLOR=0
set CI=1
set PIP_PROGRESS_BAR=off
set PIP_DISABLE_PIP_VERSION_CHECK=1
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

echo PreFlight checks started %DATE% %TIME%> "%LOG%"

rem ---------------- backend ----------------
cd /d "%ROOT%\apps\api"
set "PY=.venv\Scripts\python.exe"

if not exist "%PY%" (
  echo [backend] creating venv
  echo ===== STEP: create venv =====>> "%LOG%"
  py -m venv .venv >> "%LOG%" 2>&1
)

echo [backend] python version
echo ===== STEP: python version =====>> "%LOG%"
%PY% --version >> "%LOG%" 2>&1
echo EXIT: %ERRORLEVEL% >> "%LOG%"

echo [backend] ffmpeg version
echo ===== STEP: ffmpeg version =====>> "%LOG%"
ffmpeg -version >> "%LOG%" 2>&1
echo EXIT: %ERRORLEVEL% >> "%LOG%"

echo [backend] upgrading pip
echo ===== STEP: pip upgrade =====>> "%LOG%"
%PY% -m pip install --quiet --timeout 60 --retries 10 --upgrade pip >> "%LOG%" 2>&1
echo EXIT: %ERRORLEVEL% >> "%LOG%"

echo [backend] installing dependencies (may take several minutes)
echo ===== STEP: pip install =====>> "%LOG%"
%PY% -m pip install --quiet --resume-retries 20 --timeout 60 --retries 10 -e ".[dev]" >> "%LOG%" 2>&1
echo EXIT: %ERRORLEVEL% >> "%LOG%"

echo [backend] installed versions
echo ===== STEP: pip freeze =====>> "%LOG%"
%PY% -m pip freeze --exclude-editable >> "%LOG%" 2>&1
echo EXIT: %ERRORLEVEL% >> "%LOG%"

echo [backend] ruff check
echo ===== STEP: ruff check =====>> "%LOG%"
%PY% -m ruff check . >> "%LOG%" 2>&1
echo EXIT: %ERRORLEVEL% >> "%LOG%"

echo [backend] ruff format
echo ===== STEP: ruff format =====>> "%LOG%"
%PY% -m ruff format --check . >> "%LOG%" 2>&1
echo EXIT: %ERRORLEVEL% >> "%LOG%"

echo [backend] mypy
echo ===== STEP: mypy =====>> "%LOG%"
%PY% -m mypy >> "%LOG%" 2>&1
echo EXIT: %ERRORLEVEL% >> "%LOG%"

echo [backend] pytest
echo ===== STEP: pytest =====>> "%LOG%"
%PY% -m pytest -q >> "%LOG%" 2>&1
echo EXIT: %ERRORLEVEL% >> "%LOG%"

echo [backend] export OpenAPI schema
echo ===== STEP: export openapi =====>> "%LOG%"
%PY% ..\..\scripts\export_openapi.py >> "%LOG%" 2>&1
echo EXIT: %ERRORLEVEL% >> "%LOG%"

echo [backend] alembic SQL preview (nothing is applied)
echo ===== STEP: alembic sql =====>> "%LOG%"
%PY% -m alembic upgrade head --sql > "%SQL%" 2>> "%LOG%"
echo EXIT: %ERRORLEVEL% >> "%LOG%"

rem ---------------- frontend ----------------
cd /d "%ROOT%"

echo [frontend] npm install (may take several minutes)
echo ===== STEP: npm install =====>> "%LOG%"
call npm install --no-fund --no-audit >> "%LOG%" 2>&1
echo EXIT: %ERRORLEVEL% >> "%LOG%"

echo [frontend] installed versions
echo ===== STEP: npm ls =====>> "%LOG%"
call npm ls --workspace apps/web --depth 0 >> "%LOG%" 2>&1
echo EXIT: %ERRORLEVEL% >> "%LOG%"

echo [frontend] generate API types
echo ===== STEP: generate api types =====>> "%LOG%"
call npm run generate:api >> "%LOG%" 2>&1
echo EXIT: %ERRORLEVEL% >> "%LOG%"

echo [frontend] eslint
echo ===== STEP: eslint =====>> "%LOG%"
call npm run lint >> "%LOG%" 2>&1
echo EXIT: %ERRORLEVEL% >> "%LOG%"

echo [frontend] typecheck
echo ===== STEP: typecheck =====>> "%LOG%"
call npm run typecheck >> "%LOG%" 2>&1
echo EXIT: %ERRORLEVEL% >> "%LOG%"

echo [frontend] vitest
echo ===== STEP: vitest =====>> "%LOG%"
call npm run test >> "%LOG%" 2>&1
echo EXIT: %ERRORLEVEL% >> "%LOG%"

echo [frontend] prettier
echo ===== STEP: prettier =====>> "%LOG%"
call npm run format:check >> "%LOG%" 2>&1
echo EXIT: %ERRORLEVEL% >> "%LOG%"

echo [frontend] build
echo ===== STEP: next build =====>> "%LOG%"
call npm run build:web >> "%LOG%" 2>&1
echo EXIT: %ERRORLEVEL% >> "%LOG%"

echo ===== ALL DONE %DATE% %TIME% =====>> "%LOG%"
echo.
echo Done. Results: tmp\check.log
findstr /B /C:"===== STEP" /C:"EXIT:" "%LOG%"
endlocal
