@echo off
REM Starts the trading dashboard and opens it in Google Chrome. Double-click this file, or add a
REM shortcut to it in shell:startup so it starts when you log in to Windows.
cd /d "%~dp0"
call .venv\Scripts\activate.bat

REM Open Chrome once the server is up (falls back to the default browser if Chrome isn't installed)
start "" /min cmd /c "timeout /t 6 /nobreak >nul & (start "" chrome http://localhost:8501 || start "" http://localhost:8501)"

streamlit run app.py --server.headless true
pause
