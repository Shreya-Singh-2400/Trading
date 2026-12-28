"""
NSE's F&O ban list: stocks whose open interest crossed 95% of the market-wide position limit. While a
stock is on it, no new F&O positions can be opened in it (only exits), though its shares trade normally.

Read from NSE's daily file (nsearchives.nseindia.com/content/fo/fo_secban.csv), cached for an hour.
If it can't be read, nothing is marked and the Stocks page says so.
"""

import json
import re
import time
from pathlib import Path

URL = "https://nsearchives.nseindia.com/content/fo/fo_secban.csv"
CACHE = Path(__file__).resolve().parent / ".cache" / "fo_ban.json"
MAX_AGE = 3600


def _fetch():
    import news
    s = news._nse_session()
    r = s.get(URL, timeout=(3, 5))
    r.raise_for_status()
    text = r.text
    # "Securities in Ban For Trade Date 28-DEC-2026:" then lines like "1,SAIL"
    m = re.search(r"Trade Date\s+([0-9A-Za-z-]+)", text)
    syms = sorted({ln.split(",")[1].strip().upper() for ln in text.splitlines()
                   if re.match(r"^\s*\d+\s*,\s*[A-Za-z0-9&\-]+", ln)})
    return {"date": m.group(1) if m else "", "symbols": syms, "fetched": time.time()}


def get():
    """{'date', 'symbols': [...], 'error'}; cached for an hour."""
    try:
        d = json.loads(CACHE.read_text(encoding="utf-8"))
        if time.time() - d.get("fetched", 0) < MAX_AGE:
            return d
    except (OSError, ValueError):
        d = None
    try:
        new = _fetch()
        CACHE.parent.mkdir(exist_ok=True)
        CACHE.write_text(json.dumps(new), encoding="utf-8")
        return new
    except Exception as exc:
        out = dict(d or {"symbols": []}, error=str(exc)[:100])
        return out
