"""
"Before the open": overnight global cues for the Indian open, from Yahoo Finance's public chart data
(the same numbers as finance.yahoo.com), fetched from the laptop and cached 10 minutes.

  US (last close): S&P 500, Nasdaq, Dow     — how Wall Street finished overnight
  US futures now:  S&P 500 futures            — any move since the US close
  Asia now:        Nikkei, Hang Seng, Kospi  — open before India
  Others:          Brent crude, USD/INR, US VIX

One-line read: a weighted average of these moves (US close and Asia most), mapped to
"global cues positive / negative / mixed". It is a lean for the open, not a forecast of the day.

GIFT Nifty (NSE IX, the most direct pointer to the open) has no free official data feed this app
can read reliably, so it is not shown; the read says so instead of guessing.
"""

import json
import time
from pathlib import Path

CACHE = Path(__file__).resolve().parent / ".cache" / "global_cues.json"
MAX_AGE = 600
URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=5d&interval=1d"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0 Safari/537.36"}

# (symbol, name, group, weight in the read; + means "up is good for India", - means up is bad)
ITEMS = [
    ("^GSPC", "S&P 500", "US close", 2.0),
    ("^IXIC", "Nasdaq", "US close", 1.0),
    ("^DJI", "Dow", "US close", 1.0),
    ("ES=F", "S&P 500 futures", "US futures now", 1.5),
    ("^N225", "Nikkei", "Asia now", 1.0),
    ("^HSI", "Hang Seng", "Asia now", 1.0),
    ("^KS11", "Kospi", "Asia now", 1.0),
    ("BZ=F", "Brent crude", "Others", -0.5),     # costlier oil is bad for India
    ("INR=X", "USD/INR", "Others", -0.5),        # a weaker rupee is bad for the open
    ("^VIX", "US VIX", "Others", -0.03),         # fear index: its % moves are large, so a small weight
]


def _one(sym):
    import requests
    r = requests.get(URL.format(sym=sym), headers=UA, timeout=8)
    r.raise_for_status()
    res = (r.json().get("chart") or {}).get("result") or []
    if not res:
        return None
    m = res[0].get("meta") or {}
    price = m.get("regularMarketPrice")
    closes = [c for c in ((res[0].get("indicators") or {}).get("quote") or [{}])[0].get("close") or [] if c]
    # The change vs the previous session's close: if the last daily bar is the current one (its close is
    # the live price), compare with the bar before it; otherwise with the last bar
    prev = None
    if closes and isinstance(price, (int, float)):
        prev = closes[-2] if abs(closes[-1] - price) <= 1e-6 * max(price, 1) and len(closes) >= 2 else closes[-1]
    if not (isinstance(price, (int, float)) and isinstance(prev, (int, float)) and prev):
        return None
    return {"price": float(price), "chg_pct": round((price / prev - 1) * 100, 2), "at": m.get("regularMarketTime")}


def fetch():
    out, errs = {}, 0
    for sym, name, group, w in ITEMS:
        try:
            v = _one(sym)
        except Exception:
            v, errs = None, errs + 1
        if v:
            out[sym] = dict(v, name=name, group=group, weight=w)
    return {"items": out, "fetched": time.time(), "errors": errs}


def get():
    """Cached global cues ({} if they couldn't be read)."""
    try:
        d = json.loads(CACHE.read_text(encoding="utf-8"))
        if time.time() - d.get("fetched", 0) < MAX_AGE:
            return d
    except (OSError, ValueError):
        d = None
    try:
        new = fetch()
        if new["items"]:
            CACHE.parent.mkdir(exist_ok=True)
            CACHE.write_text(json.dumps(new), encoding="utf-8")
            return new
    except Exception:
        pass
    return d or {}


def read(d):
    """(lean -1/0/+1, score, one plain line) from the cues."""
    items = (d or {}).get("items") or {}
    num = sum(v["weight"] * v["chg_pct"] for v in items.values())
    den = sum(abs(v["weight"]) for v in items.values() if abs(v["weight"]) >= 0.5)
    if not den:
        return 0, 0.0, "Global cues couldn't be read just now."
    score = num / den
    lean = 1 if score >= 0.25 else -1 if score <= -0.25 else 0
    us = items.get("^GSPC")
    asia = [v["chg_pct"] for k, v in items.items() if v["group"] == "Asia now"]
    bits = []
    if us:
        bits.append(f"US closed {'up' if us['chg_pct'] >= 0 else 'down'} ({us['chg_pct']:+.1f}% S&P 500)")
    if asia:
        a = sum(asia) / len(asia)
        bits.append(f"Asia {'up' if a >= 0 else 'down'} ({a:+.1f}% on average)")
    word = {1: "Global cues positive: a higher open is more likely",
            -1: "Global cues negative: a lower open is more likely", 0: "Global cues mixed: no clear lean for the open"}[lean]
    return lean, round(score, 2), f"{word}. " + "; ".join(bits) + "."
