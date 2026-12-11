@echo off
cd /d "%~dp0.."
py -3 -m venv "%~dp0agent-env"
if errorlevel 1 goto failed
"%~dp0agent-env\Scripts\python.exe" -m pip install -r "%~dp0agent-requirements.txt"
if errorlevel 1 goto failed
echo Setup complete. Open the connection settings next.
pause
exit /b 0
:failed
echo Setup failed. Install 64-bit Python 3.12 or newer and retry.
pause
exit /b 1
