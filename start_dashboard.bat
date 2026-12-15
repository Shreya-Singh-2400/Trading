@echo off
REM Starts the trading dashboard. Double-click this file, or add a shortcut to it
REM in shell:startup so it starts when you log in to Windows.
cd /d "%~dp0"
call .venv\Scripts\activate.bat
streamlit run app.py --server.headless true
pause
