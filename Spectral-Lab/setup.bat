@echo off
setlocal
cd /d "%~dp0"
echo Setting up Spectral Lab Python packages. NI-DAQmx is a separate Windows driver.
if not exist ".venv\Scripts\python.exe" python -m venv .venv
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip check
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -c "import numpy, h5py, PyQt6.QtWidgets, pyqtgraph, pyNastran.bdf.bdf, nidaqmx"
if errorlevel 1 goto failed
echo ready>".venv\.ready"
".venv\Scripts\python.exe" -m spectral_lab.bench
echo Use run.bat to open Spectral Lab.
pause
exit /b 0
:failed
echo Setup failed. Check Python 3.11, your internet connection, and the messages above.
pause
exit /b 1
