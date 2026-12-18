@echo off
rem BRE-QRT launcher. Examples:
rem   qrt.bat run 2026Q4 --open     check, compute, reconcile with the second floor, open the dashboard
rem   qrt.bat reconcile 2026Q4      where we differ from the second floor
rem   qrt.bat --help                every command
rem Double-click (no arguments): an interactive menu that stays open.
rem The first run creates a private Python environment in .venv (a few minutes).
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Creating the Python environment ^(first run only^)...
  where uv >nul 2>nul
  if errorlevel 1 (
    python -m venv .venv || goto :fail
    ".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt || goto :fail
  ) else (
    uv venv .venv --python 3.13 || goto :fail
    uv pip install --system-certs --python .venv\Scripts\python.exe -r requirements.txt || goto :fail
  )
)
".venv\Scripts\python.exe" -m qrt %*
set "rc=%errorlevel%"
if "%~1"=="" if not "%rc%"=="0" pause
exit /b %rc%
:fail
echo Setup failed - see the message above.
if "%~1"=="" pause
exit /b 1
