@echo off
REM Retrains the forecast models after the close, even if the dashboard isn't open.
REM Set it up once (Command Prompt, in this folder):
REM   schtasks /Create /TN "Trading retrain" /TR "\"%CD%\retrain.bat\"" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 16:05
REM The laptop must be on (or asleep with "wake to run" ticked in Task Scheduler) at 16:05.
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python forecast.py > retrain_last.log 2>&1
