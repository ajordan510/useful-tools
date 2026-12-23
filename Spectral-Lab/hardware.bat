@echo off
setlocal
cd /d "%~dp0"
set "PYTHON=python"
if exist ".venv\.ready" set "PYTHON=.venv\Scripts\python.exe"
"%PYTHON%" -m spectral_lab --hardware
if errorlevel 1 (
    echo If Python or the desktop packages are missing, see README.md.
    pause
    exit /b 1
)
