"""
Premium stops for options, scaled to how far the option is from its strike, and a running check of
which stop % would have kept the most on your own trades.

Scale (by |delta|: how much the option moves for each point of the underlying):
  >= 0.35 (near the strike)   25% below your buy price
  0.15 - 0.35 (moderately far) 40%
  < 0.15 (far out, cheap)       50%   (here position size protects more than any stop)
The underlying's stop still applies: exit at whichever comes first.

The check: every option you hold is tracked while the dashboard is open (lowest and last premium
seen, in .cache/stop_track.json). For trades that are over, it works out what each stop % (20, 25,
40, 50) would have left you with: the stop's loss if the premium ever fell that far, otherwise the
last price seen. Approximate: prices between reads, and exits at a target, aren't modelled.
"""

import json
import time
from datetime import date
from pathlib import Path

PATH = Path(__file__).resolve().parent / ".cache" / "stop_track.json"
TRIES = (20, 25, 40, 50)
MIN_TRADES = 5
_MEM = {"data": None, "saved": 0.0}


def stop_pct(delta):
    d = abs(delta) if isinstance(delta, (int, float)) else None
    if d is None:
        return 40
    return 25 if d >= 0.35 else 40 if d >= 0.15 else 50


ADAPT_AFTER = 30     # finished trades before the stop % follows what has worked best on your trades


def stop_for(delta):
    """(premium stop %, why): the best % from the stop check once it has ADAPT_AFTER finished trades,
    else the distance-from-strike scale."""
    s = summary()
    if s["n"] >= ADAPT_AFTER and s.get("best"):
        return s["best"], f"best on your last {s['n']} trades"
    return stop_pct(delta), "for how far it is from the strike"


def bucket(delta):
    p = stop_pct(delta)
    return {25: "near the strike", 40: "moderately far", 50: "far out"}[p]


def _load():
    if _MEM["data"] is None:
        try:
            _MEM["data"] = json.loads(PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _MEM["data"] = {}
    return _MEM["data"]


def track(symbol, avg, ltp, delta=None):
    """Record one live premium for an option you hold."""
    if not (isinstance(avg, (int, float)) and avg > 0 and isinstance(ltp, (int, float)) and ltp > 0):
        return
    d = _load()
    k = f"{symbol}|{avg:.2f}"
    now = time.time()
    r = d.setdefault(k, {"symbol": symbol, "avg": avg, "min": ltp, "max": ltp, "first": now,
                         "day": date.today().isoformat(), "bucket": bucket(delta)})
    r["min"], r["max"], r["last"], r["seen"] = min(r["min"], ltp), max(r["max"], ltp), ltp, now
    if now - _MEM["saved"] > 30:
        try:
            PATH.parent.mkdir(exist_ok=True)
            PATH.write_text(json.dumps(d), encoding="utf-8")
            _MEM["saved"] = now
        except OSError:
            pass


def summary():
    """{'n': closed trades, 'by_pct': {pct: average result %}, 'best': pct or None} (worked out once a minute)"""
    now = time.time()
    hit = _MEM.get("summary")
    if hit and now - hit[0] < 60:
        return hit[1]
    d = _load()
    closed = [r for r in d.values() if r.get("last") and now - r.get("seen", now) > 3600]
    out = {"n": len(closed), "by_pct": {}, "best": None}
    if not closed:
        return out
    for pct in TRIES:
        res = []
        for r in closed:
            stop = r["avg"] * (1 - pct / 100)
            res.append(-pct if r["min"] <= stop else (r["last"] / r["avg"] - 1) * 100)
        out["by_pct"][pct] = round(sum(res) / len(res), 1)
    if out["n"] >= MIN_TRADES:
        out["best"] = max(out["by_pct"], key=out["by_pct"].get)
    _MEM["summary"] = (now, out)
    return out


def line():
    """One plain sentence for the page."""
    s = summary()
    if s["n"] < MIN_TRADES:
        return (f"Stop check: collecting your option trades ({s['n']} of {MIN_TRADES} finished) to see which premium "
                "stop (20 / 25 / 40 / 50%) keeps the most.")
    parts = ", ".join(f"{p}% → {v:+.1f}%" for p, v in s["by_pct"].items())
    return (f"Stop check on your last {s['n']} option trades (average result per trade if each stop had been used): "
            f"{parts}. Best so far: {s['best']}%.")
