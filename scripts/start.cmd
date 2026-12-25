@echo off
cd /d "%~dp0.."
set "PY=%ProgramFiles%\PostgreSQL\18\pgAdmin 4\python\python.exe"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" -B -X utf8 launch.py %*
if errorlevel 1 (
    pause
    exit /b 1
)
