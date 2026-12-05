@echo off
rem Запуск InfraWatch AI 360 двойным щелчком (использует .venv проекта)
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Sozdayu virtualnoe okruzhenie i stavlyu zavisimosti...
    py -3 -m venv .venv || python -m venv .venv
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)
".venv\Scripts\python.exe" main.py
if errorlevel 1 pause
