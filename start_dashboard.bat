@echo off
REM Starts the trading dashboard. Double-click this file, or add a shortcut to it
REM in shell:startup so it starts when you log in to Windows.
REM Each start first fetches the latest merged code from GitHub (git pull) and any new
REM packages, so a restart is all you need after merging a PR.
cd /d "%~dp0"
call .venv\Scripts\activate.bat
echo Getting the latest version...
git pull --ff-only
if errorlevel 1 (
  echo.
  echo Couldn't update automatically ^(no internet, or files were changed on this laptop^).
  echo Starting the version you already have.
  echo.
) else (
  REM New packages only when requirements.txt changed in this update (saves 10-20 s otherwise)
  git diff --quiet HEAD@{1} HEAD -- requirements.txt 2>nul
  if errorlevel 1 (
    echo New packages needed, installing...
    pip install -q -r requirements.txt
  )
)
streamlit run app.py --server.headless true
pause
