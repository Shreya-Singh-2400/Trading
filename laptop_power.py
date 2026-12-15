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


def cancel():
    if not supported():
        return False, "Shutdown only works on the Windows laptop running the dashboard."
    result = _run(["shutdown", "/a"])
    STATE_FILE.unlink(missing_ok=True)
    if result.returncode != 0 and "1116" not in (result.stderr + result.stdout):
        # 1116 = no shutdown was in progress; that's fine
        return False, (result.stderr or result.stdout).strip()
    return True, "Shutdown cancelled."
