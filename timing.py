"""
Where the time goes: every web request (news sites, NSE, Yahoo...) and every Groww call that takes
longer than a second is written to .cache/slow_<date>.log, plus how long each full market read took.
Open that file to see why a start was slow.
"""

import threading
import time
from datetime import datetime
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parent / ".cache"
SLOW = 1.0
_LOCK = threading.Lock()


def note(label, seconds, ok=True):
    if seconds < SLOW:
        return
    try:
        LOG_DIR.mkdir(exist_ok=True)
        line = f"{datetime.now():%H:%M:%S}  {seconds:5.1f} s  {'' if ok else 'FAILED  '}{label}\n"
        with _LOCK, (LOG_DIR / f"slow_{datetime.now():%Y-%m-%d}.log").open("a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def install():
    """Time every requests call (once per process)."""
    import requests
    if getattr(requests.Session.request, "_timed", False):
        return
    orig = requests.Session.request

    def timed(self, method, url, *a, **k):
        t0 = time.time()
        try:
            r = orig(self, method, url, *a, **k)
            note(f"{method} {str(url)[:90]}", time.time() - t0)
            return r
        except Exception:
            note(f"{method} {str(url)[:90]}", time.time() - t0, ok=False)
            raise

    timed._timed = True
    requests.Session.request = timed
