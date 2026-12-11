@echo off
cd /d "%~dp0.."
start "" "%~dp0agent-env\Scripts\pythonw.exe" -m quality_inspection.agent --configure
