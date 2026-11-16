@echo off
REM One-time setup. Needs Python 3.11+ and ffmpeg (see README).
cd /d %~dp0
python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
if not exist config.yaml copy config.example.yaml config.yaml
if not exist .env copy .env.example .env
echo.
echo Setup done. Now fill in .env and config.yaml, then run start.bat
pause
