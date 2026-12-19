@echo off
cd /d "%~dp0"
start "" http://localhost:8600
python app.py --demo %*
pause
