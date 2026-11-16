@echo off
cd /d %~dp0
call .venv\Scripts\activate.bat
REM keep yt-dlp fresh: YouTube changes often and old versions break
pip install -q -U yt-dlp
python main.py
pause
