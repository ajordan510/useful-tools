@echo off
setlocal
cd /d "%~dp0"
set "PYTHON=python"
if exist ".venv\.ready" set "PYTHON=.venv\Scripts\python.exe"
"%PYTHON%" -m spectral_lab
if errorlevel 1 (
    echo If packages are missing, run setup.bat and try again.
    pause
    exit /b 1
)
