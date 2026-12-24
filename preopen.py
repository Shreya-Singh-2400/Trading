"""
Pre-open read and breadth through the day.

Pre-open (09:00-09:08): NSE collects orders and sets each stock's opening price. Its pre-open
page shows the index's % change and how many of the index's stocks are up / down. The lead reads
it to judge where the index will go after 09:15:
  - gap up AND most stocks up    -> buyers are broad: the open tends to hold / extend
  - gap up but most stocks down  -> a few heavyweights lifted it: the gap often fades
  - and the mirror for a gap down.

Source: NSE's pre-open data (same as nseindia.com > Market Data > Pre-Open Market). If NSE can't
be reached, the read is rebuilt at 09:15 from Groww: the index's first candle open and the
index stocks' first prices vs yesterday's close.

Breadth through the day: every refresh appends (time, index stocks up/down, Nifty 500 up/down,
index price) to breadth_log/<date>.csv, so the card can show whether breadth is improving or
worsening, and the history can later be used by the forecast model.
"""
import csv
import json
import time
from pathlib import Path

CACHE = Path(__file__).with_name(".cache")
LOG_DIR = Path(__file__).with_name("breadth_log")
NSE_HOME = "https://www.nseindia.com"
NSE_PREOPEN = "https://www.nseindia.com/api/market-data-pre-open?key={key}"
KEYS = {"NIFTY": "NIFTY", "BANKNIFTY": "BANKNIFTY"}
_NSE_FAILED_AT = {}


def _path(symbol, day):
    return CACHE / f"preopen_{symbol}_{day}.json"


def _from_nse(symbol):
    import requests
    s = requests.Session()
    s.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
                      "Accept": "application/json", "Referer": NSE_HOME + "/market-data/pre-open-market-cm-and-emerge-market"})
    s.get(NSE_HOME, timeout=(3, 5))
    r = s.get(NSE_PREOPEN.format(key=KEYS[symbol]), timeout=(3, 5))
    r.raise_for_status()
    j = r.json()
    adv, dec, unch = j.get("advances"), j.get("declines"), j.get("unchanged")
    if adv is None or dec is None:
        return None
    return {"advances": int(adv), "declines": int(dec), "unchanged": int(unch or 0), "source": "NSE pre-open"}


def read(symbol, day, now_hm, index_open_chg=None, movers=None, provider=None):
    """
    The day's pre-open read, cached once found. Tries NSE from 09:08; if NSE can't be reached,
    rebuilds it from Groww after 09:16 (each index stock's opening price vs yesterday's close).
    index_open_chg: the index's % change at its 09:15 open (from Groww candles).
    movers: the index stocks read (movers.read) for the fallback count.
    """
    path = _path(symbol, day)
    try:
        hit = json.loads(path.read_text())
        if hit.get("advances") is not None and (hit.get("chg_pct") is not None or index_open_chg is None):
            return hit
    except (OSError, ValueError):
        hit = None
    if now_hm < (9, 8):
        return None
    got = None
    global _NSE_FAILED_AT
    if time.time() - _NSE_FAILED_AT.get(symbol, 0) > 900:      # after a failure, try NSE again in 15 min
        try:
            got = _from_nse(symbol)
        except Exception:
            got = None
        if got is None:
            _NSE_FAILED_AT[symbol] = time.time()
    if got is None and now_hm >= (9, 16) and provider is not None:
        try:
            import movers as mv
            got = mv.opening_breadth(provider, symbol, day)
        except Exception:
            got = None
    if got is None:
        return None
    got["chg_pct"] = round(index_open_chg, 2) if isinstance(index_open_chg, (int, float)) else None
    got.update(_verdict(got))
    try:
        CACHE.mkdir(exist_ok=True)
        path.write_text(json.dumps(got))
    except OSError:
        pass
    return got


def _verdict(p):
    adv, dec = p["advances"], p["declines"]
    ratio = adv / max(dec, 1)
    chg = p.get("chg_pct")
    if chg is None:
        lean = "BULLISH" if ratio >= 1.5 else "BEARISH" if ratio <= 0.67 else "NEUTRAL"
        text = f"{adv} up, {dec} down before the open."
    elif chg >= 0.15 and ratio >= 1.3:
        lean, text = "BULLISH", "Gap up with most stocks up: broad buying, the open tends to hold or extend."
    elif chg <= -0.15 and ratio <= 0.77:
        lean, text = "BEARISH", "Gap down with most stocks down: broad selling, the open tends to hold or extend."
    elif chg >= 0.15 and ratio < 1:
        lean, text = "BEARISH", "Gap up but most stocks down: a few heavyweights lifted it; such gaps often fade."
    elif chg <= -0.15 and ratio > 1:
        lean, text = "BULLISH", "Gap down but most stocks up: a few heavyweights pulled it; such gaps often recover."
    else:
        lean = "BULLISH" if ratio >= 1.5 else "BEARISH" if ratio <= 0.67 else "NEUTRAL"
        text = "Flat open; breadth " + ("leans up." if lean == "BULLISH" else "leans down." if lean == "BEARISH" else "is balanced.")
    return {"lean": lean, "ratio": round(ratio, 2), "text": text}


def apply(rec, pre, now_hm):
    """In the first 30 minutes, add the pre-open lean as a reason or a warning to a buy suggestion."""
    if not pre or now_hm > (9, 45) or not rec or rec.get("action") not in ("BUY_CALL", "BUY_PUT"):
        return
    want = "BULLISH" if rec["action"] == "BUY_CALL" else "BEARISH"
    if pre["lean"] == want:
        rec.setdefault("reasons", []).append(f"Pre-open agrees: {pre['text']}")
    elif pre["lean"] != "NEUTRAL":
        rec.setdefault("warnings", []).append(f"Pre-open disagrees: {pre['text']}")


# ---- breadth through the day ----

FIELDS = ["time", "idx_up", "idx_down", "all_up", "all_down", "price"]


def log_breadth(symbol, day, hm, movers, broad, price):
    """Append one row per refresh (skips repeats within the same minute)."""
    if not movers and not (broad and not broad.get("loading")):
        return
    LOG_DIR.mkdir(exist_ok=True)
    path = LOG_DIR / f"{symbol}_{day}.csv"
    stamp = f"{hm[0]:02d}:{hm[1]:02d}"
    rows = history(symbol, day)
    if rows and rows[-1]["time"] == stamp:
        return
    b = broad if broad and not broad.get("loading") else {}
    new = not path.exists()
    with path.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow({"time": stamp, "idx_up": (movers or {}).get("up", ""), "idx_down": (movers or {}).get("down", ""),
                    "all_up": b.get("up", ""), "all_down": b.get("down", ""), "price": price or ""})


def history(symbol, day):
    path = LOG_DIR / f"{symbol}_{day}.csv"
    try:
        with path.open() as f:
            return list(csv.DictReader(f))
    except OSError:
        return []


def trend(symbol, day, minutes=30):
    """How breadth changed over the last `minutes`: {"from", "to", "change", "points", "word"} for index stocks."""
    rows = [r for r in history(symbol, day) if r.get("idx_up") not in ("", None)]
    if len(rows) < 2:
        return None
    last = rows[-1]
    h, m = map(int, last["time"].split(":"))
    cut = h * 60 + m - minutes
    base = next((r for r in rows if int(r["time"][:2]) * 60 + int(r["time"][3:]) >= cut), rows[0])
    a, b = int(base["idx_up"]), int(last["idx_up"])
    pts = [int(r["idx_up"]) - int(r["idx_down"] or 0) for r in rows[-60:]]
    word = "improving" if b - a >= 3 else "worsening" if a - b >= 3 else "steady"
    return {"from": a, "to": b, "since": base["time"], "change": b - a, "points": pts, "word": word}
