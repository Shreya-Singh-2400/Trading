@echo off
REM Retrains the forecast models after the close, even if the dashboard isn't open.
REM Set it up once (PowerShell, in this folder; see README "Running it"):
REM   $a = New-ScheduledTaskAction -Execute "$PWD\retrain.bat" -WorkingDirectory "$PWD"
REM   $t = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 15:45
REM   Register-ScheduledTask -TaskName "Trading retrain" -Action $a -Trigger $t
REM The laptop must be on (or asleep with "wake to run" ticked in Task Scheduler) at 15:45.
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python forecast.py > retrain_last.log 2>&1
python stock_model.py >> retrain_last.log 2>&1
