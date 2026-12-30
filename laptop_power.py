"""
Schedule or cancel a Windows shutdown of the laptop running the dashboard,
so it can be switched off from the phone after market hours.

Uses Windows' own `shutdown` command (no admin rights needed for the
signed-in user). The scheduled time is kept in a small file next to the
app so every browser (laptop and phone) sees the same schedule.
"""

import json
import os
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

STATE_FILE = Path(__file__).with_name(".shutdown_schedule.json")


def supported() -> bool:
    return os.name == "nt"


def _run(args):
    return subprocess.run(args, capture_output=True, text=True, timeout=15)


def status(now: datetime):
    """The scheduled shutdown time, or None."""
    try:
        at = datetime.fromisoformat(json.loads(STATE_FILE.read_text())["at"])
    except (FileNotFoundError, KeyError, ValueError, json.JSONDecodeError):
        return None
    if at <= now - timedelta(minutes=2):  # already happened or was cancelled outside the app
        STATE_FILE.unlink(missing_ok=True)
        return None
    return at


def schedule(at: datetime, now: datetime):
    """Schedule a shutdown at `at` (local time). Returns (ok, message)."""
    if not supported():
        return False, "Shutdown only works on the Windows laptop running the dashboard."

    seconds = max(60, int((at - now).total_seconds()))
    _run(["shutdown", "/a"])  # replace any earlier schedule
    result = _run([
        "shutdown", "/s", "/t", str(seconds),
        "/c", f"Trading dashboard: shutting down at {at:%H:%M}. Run 'shutdown /a' to cancel.",
    ])
    if result.returncode != 0:
        return False, (result.stderr or result.stdout or "Windows refused the shutdown request.").strip()

    at = now + timedelta(seconds=seconds)
    STATE_FILE.write_text(json.dumps({"at": at.isoformat(timespec="seconds")}))
    return True, f"Laptop will shut down at {at:%H:%M}."


def skipped_today(now: datetime):
    try:
        return SKIP_FILE.read_text().strip() == f"{now:%Y-%m-%d}"
    except OSError:
        return False


def cancel(now: datetime = None):
    """Stop a countdown that's running, and skip today's daily shutdown if it's still ahead."""
    if not supported():
        return False, "Shutdown only works on the Windows laptop running the dashboard."
    now = now or datetime.now()
    result = _run(["shutdown", "/a"])
    STATE_FILE.unlink(missing_ok=True)
    if daily_time() and now.weekday() < 5:
        # Before 16:00 there's no countdown to abort yet: the Windows task would start a fresh one at 16:00.
        # This file tells the task to skip today.
        SKIP_FILE.write_text(f"{now:%Y-%m-%d}")
    if result.returncode != 0 and "1116" not in (result.stderr + result.stdout):
        # 1116 = no shutdown was in progress; that's fine
        return False, (result.stderr or result.stdout).strip()
    return True, ("Shutdown cancelled, including today's daily one." if daily_time() else "Shutdown cancelled.")


# ============================================================
# Every weekday at a fixed time (Windows Task Scheduler)
# ============================================================
# A task in Windows' Task Scheduler runs `shutdown /s /t 120` Monday to Friday
# at the chosen time, so it keeps working even when the dashboard isn't
# running. The 2-minute countdown leaves time to press Cancel shutdown.
# Weekends are skipped. It stays on until "Stop daily shutdown" is pressed.

TASK_NAME = "TradingDashboard Daily Shutdown"
DAILY_FILE = Path(__file__).with_name(".shutdown_daily.json")
DAILY_DAYS = "MON,TUE,WED,THU,FRI"


# The task starts Windows' 2-minute countdown and then watches the clock. If the laptop goes to sleep
# during those 2 minutes (lid closed), Windows would otherwise resume the countdown on every wake,
# showing "shutting down in 2 minutes" the next morning. After a sleep (the clock jumps 30 s+), the
# watcher cancels it instead.
WATCH_PS = ("$s='{msg}'; shutdown.exe /s /t 120 /c $s; $last=Get-Date; $end=$last.AddSeconds(125); "
            "while((Get-Date) -lt $end){{ Start-Sleep -Seconds 3; $n=Get-Date; "
            "if(($n-$last).TotalSeconds -gt 30){{ shutdown.exe /a; break }}; $last=$n }}")


SKIP_FILE = Path(__file__).with_name(".shutdown_skip")       # holds a date: no daily shutdown that day
SCRIPT_FILE = Path(__file__).with_name("daily_shutdown.ps1")   # what the Windows task runs


def _daily_action():
    """The task runs a small script next to the app: it first checks whether today's shutdown was cancelled
    (Cancel shutdown before 16:00 writes today's date to .shutdown_skip), then starts the 2-minute countdown."""
    ps = WATCH_PS.format(msg="Trading dashboard: daily shutdown in 2 minutes. Run shutdown /a to cancel.")
    skip = (f"$f='{SKIP_FILE}'; if((Test-Path $f) -and ((Get-Content $f -Raw).Trim() -eq (Get-Date -Format 'yyyy-MM-dd')))"
            "{ exit }")
    try:
        SCRIPT_FILE.write_text(skip + "\r\n" + ps + "\r\n", encoding="utf-8")
    except OSError:
        pass
    return f'powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "{SCRIPT_FILE}"'


def refresh_daily_task():
    """Re-create the daily task with the current action (older versions used a bare 2-minute countdown)."""
    hhmm = daily_time()
    if not hhmm or not supported():
        return
    marker = DAILY_FILE.with_name(".shutdown_daily_v3")   # v3: runs daily_shutdown.ps1, which honours a skip
    if marker.exists():
        if not SCRIPT_FILE.exists():
            _daily_action()          # the script the task runs went missing: write it again
        return
    ok, _ = daily_on(hhmm)
    if ok:
        marker.write_text("1")


def daily_time():
    """'16:00' if the daily shutdown is on, else None."""
    try:
        return json.loads(DAILY_FILE.read_text())["time"]
    except (FileNotFoundError, KeyError, ValueError, json.JSONDecodeError):
        return None


def daily_on(hhmm="16:00"):
    if not supported():
        return False, "Shutdown only works on the Windows laptop running the dashboard."
    result = _run([
        "schtasks", "/Create", "/TN", TASK_NAME, "/SC", "WEEKLY", "/D", DAILY_DAYS,
        "/ST", hhmm, "/TR", _daily_action(), "/F",
    ])
    if result.returncode != 0:
        return False, (result.stderr or result.stdout or "Windows refused to create the task.").strip()
    DAILY_FILE.write_text(json.dumps({"time": hhmm}))
    return True, f"The laptop will shut down every weekday at {hhmm} (2-minute warning first)."


def daily_off():
    if not supported():
        return False, "Shutdown only works on the Windows laptop running the dashboard."
    result = _run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"])
    DAILY_FILE.unlink(missing_ok=True)
    out = (result.stderr + result.stdout).lower()
    if result.returncode != 0 and "cannot find" not in out and "does not exist" not in out:
        return False, (result.stderr or result.stdout).strip()
    return True, "Daily shutdown stopped."


def next_daily(now: datetime):
    """Today's daily shutdown time if it is still ahead (weekdays), else None."""
    hhmm = daily_time()
    if not hhmm or now.weekday() >= 5:
        return None
    h, m = (int(x) for x in hhmm.split(":"))
    at = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if skipped_today(now):
        return None
    return at if at > now - timedelta(minutes=2) else None
