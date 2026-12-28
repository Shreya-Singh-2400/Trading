"""
Opening-range breakouts on the Stocks tab: catch a news stock the moment it leaves its first half hour.

  opening range = high and low of the first 30 minutes (09:15-09:45), from Groww's 5-minute candles,
                  read once a day per stock, only for stocks in the news
  breakout      = the price crosses above the range high (or below the low) in the same direction as the
                  stock's news; noted the first time each day, with the time
  levels        = stop on the other side of the range, or at its middle if that's too far (3% at most);
                  targets 1x and 1.5x the risk

Each breakout is shown for 30 minutes and alerts once.
"""

import json
import time
from datetime import datetime
from pathlib import Path

CACHE = Path(__file__).resolve().parent / ".cache"
MAX_RISK = 3.0
SHOW_FOR = 30 * 60
PER_SCAN = 15         # new opening ranges read per scan
_STATE = {"day": None, "ranges": {}, "events": {}}


def _ranges_file(day):
    return CACHE / f"opening_range_{day}.json"


def opening_range(provider, sym, now):
    """(high, low) of 09:15-09:45 today, or None (before 09:45, or no candles)."""
    day = now.strftime("%Y-%m-%d")
    if _STATE["day"] != day:
        try:
            saved = json.loads(_ranges_file(day).read_text())
        except (OSError, ValueError):
            saved = {}
        _STATE.update(day=day, ranges=saved, events={})
    if sym in _STATE["ranges"]:
        return _STATE["ranges"][sym]
    if (now.hour, now.minute) < (9, 46):
        return None
    if _STATE.get("reads", 0) >= PER_SCAN:
        return None                      # the rest are read on the next scans (keeps each scan quick)
    _STATE["reads"] = _STATE.get("reads", 0) + 1
    try:
        import pandas as pd
        c = provider.candles("NSE", "CASH", f"NSE-{sym}", 5, 1)
        ts = pd.to_datetime(c["timestamp"])
        if getattr(ts.dt, "tz", None) is not None:
            ts = ts.dt.tz_localize(None)
        first = c[(ts.dt.date == now.date()) & (ts.dt.strftime("%H:%M") < "09:45")]
        rng = (float(first["high"].max()), float(first["low"].min())) if len(first) >= 4 else None
    except Exception:
        rng = None
    _STATE["ranges"][sym] = rng
    try:
        CACHE.mkdir(exist_ok=True)
        _ranges_file(day).write_text(json.dumps(_STATE["ranges"]))
    except OSError:
        pass
    return rng


def _first_cross(provider, sym, hi, lo, side, now):
    """("HH:MM", epoch) of the first completed 5-minute candle after 09:45 that closed beyond the range,
    "now" if none has yet (it's crossing in the current candle), or None if the candles couldn't be read."""
    if _STATE.get("reads", 0) >= PER_SCAN:
        return None
    _STATE["reads"] = _STATE.get("reads", 0) + 1
    try:
        import pandas as pd
        c = provider.candles("NSE", "CASH", f"NSE-{sym}", 5, 1)
        ts = pd.to_datetime(c["timestamp"])
        if getattr(ts.dt, "tz", None) is not None:
            ts = ts.dt.tz_localize(None)
        c = c.assign(t=ts)
        c = c[(c["t"].dt.date == now.date()) & (c["t"].dt.strftime("%H:%M") >= "09:45")]
        beyond = c[c["close"] > hi] if side > 0 else c[c["close"] < lo]
        if beyond.empty:
            return "now"
        t = beyond["t"].iloc[0]
        return t.strftime("%H:%M"), datetime(t.year, t.month, t.day, t.hour, t.minute).timestamp()
    except Exception:
        return None


def check(provider, rows, now, levels):
    """Breakouts among news stocks: [{symbol, side, level, at, entry, stop, t1, target, ...}], newest first."""
    out = []
    _STATE["reads"] = 0
    for r in rows:
        side = r.get("news_side") or 0
        if not side or not r.get("headlines"):
            continue
        rng = opening_range(provider, r["symbol"], now)
        if not rng:
            continue
        hi, lo = rng
        ltp = r["ltp"]
        crossed = ltp > hi if side > 0 else ltp < lo
        key = (r["symbol"], side)
        ev = _STATE["events"].get(key)
        inside = _STATE.setdefault("inside", set())
        if not crossed:
            inside.add(r["symbol"])
        if crossed and not ev and r["symbol"] not in inside:
            # Already beyond the range the first time this stock is seen today (e.g. the dashboard opened
            # late): find when it actually crossed, from the 5-minute candles, instead of calling it "now"
            when = _first_cross(provider, r["symbol"], hi, lo, side, now)
            if when is None:
                continue                      # read on a later scan (candle reads are limited per scan)
            if when != "now":
                _STATE["events"][key] = dict(symbol=r["symbol"], at=when[0], ts=when[1], old=True)
                inside.add(r["symbol"])       # don't flag it again today
                continue
        if ev and ev.get("old"):
            continue
        if crossed and not ev:
            level = hi if side > 0 else lo
            stop = lo if side > 0 else hi
            if abs(ltp - stop) / ltp * 100 > MAX_RISK:
                stop = (hi + lo) / 2
            if abs(ltp - stop) / ltp * 100 > MAX_RISK or (ltp - stop) * side <= 0:
                continue
            ev = dict(symbol=r["symbol"], name=r.get("name", r["symbol"]), side=side, level=level, range_hi=hi,
                      range_lo=lo, at=now.strftime("%H:%M"), ts=time.time(), price_at=ltp, stop=stop,
                      **levels(ltp, stop, side))
            _STATE["events"][key] = ev
        if ev and time.time() - ev["ts"] <= SHOW_FOR:
            out.append(dict(ev, ltp=ltp, still=crossed, headlines=r.get("headlines", [])[:2]))
    out.sort(key=lambda e: -e["ts"])
    return out
