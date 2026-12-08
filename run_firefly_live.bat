@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (".venv\Scripts\python.exe" -m firefly_live.server) else (python -m firefly_live.server)
pause
