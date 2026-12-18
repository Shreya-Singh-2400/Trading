"""
A log of every BUY CALL / BUY PUT the dashboard shows on live data, and how
each one turned out, so you can see which reads actually work.

Each new signal is written once to signal_log.csv (in this folder, not in
git). On later refreshes its outcome is filled in from the index's 1-minute
candles:
  TARGET   the index reached the target before the stop
  STOP     the index reached the stop first (or both in the same minute)
  TIMEOUT  neither within the holding time; result = index points at the end
  BTST     overnight trades: index points from entry to the next day's first
           minute (target / stop are not tracked overnight)
Results are in index points (positive = in the trade's favour), before costs;
option premiums move by roughly delta x these points.
"""

import csv
from pathlib import Path

import pandas as pd

import config

PATH = Path(__file__).resolve().parent / "signal_log.csv"
FIELDS = ["time", "symbol", "style", "action", "spot", "stop", "target", "hold_min",
          "contract", "premium", "confidence", "outcome", "result_points", "closed_at"]
HOLD = {"forecast": 30, "scalp": config.SCALP_MAX_HOLD_MIN, "swing30": config.SWING_MAX_HOLD_MIN, "btst": None}
REPEAT_MIN = {"forecast": 30, "scalp": 10, "swing30": 30, "btst": 24 * 60}


def _read():
    if not PATH.exists():
        return []
    with PATH.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _write(rows):
    with PATH.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def record(symbol, styles, asof):
    """Add BUY signals not already logged recently (same symbol, style and direction)."""
    rows = _read()
    asof = pd.Timestamp(asof)
    added = False
    for style, rec in (styles or {}).items():
        if not rec or rec.get("action") not in ("BUY_CALL", "BUY_PUT") or not rec.get("levels"):
            continue
        recent = [
            r for r in rows
            if r["symbol"] == symbol and r["style"] == style and r["action"] == rec["action"]
            and (asof - pd.Timestamp(r["time"])).total_seconds() / 60 < REPEAT_MIN[style]
        ]
        if recent:
            continue
        lv = rec["levels"]
        c = rec.get("contract") or {}
        rows.append({
            "time": asof.strftime("%Y-%m-%d %H:%M"), "symbol": symbol, "style": style, "action": rec["action"],
            "spot": lv.get("spot"), "stop": lv.get("stop"), "target": lv.get("target"), "hold_min": HOLD[style] or "",
            "contract": c.get("trading_symbol") or "", "premium": c.get("ltp") or "",
            "confidence": rec.get("confidence"), "outcome": "OPEN", "result_points": "", "closed_at": "",
        })
        added = True
    if added:
        _write(rows)


def evaluate(symbol, one_min):
    """Fill in outcomes for this symbol's open signals from 1-minute candles."""
    if one_min is None or not len(one_min):
        return
    rows = _read()
    if not rows:
        return
    df = one_min.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    changed = False

    for r in rows:
        if r["symbol"] != symbol or r["outcome"] != "OPEN":
            continue
        t0 = pd.Timestamp(r["time"])
        up = r["action"] == "BUY_CALL"
        spot = float(r["spot"])
        after = df[df["timestamp"] >= t0]

        if r["style"] == "btst":
            nxt = after[after["timestamp"].dt.date > t0.date()]
            if nxt.empty:
                continue
            first = nxt.iloc[0]
            pts = (float(first["open"]) - spot) * (1 if up else -1)
            r.update(outcome="BTST", result_points=round(pts, 2), closed_at=str(first["timestamp"])[:16])
            changed = True
            continue

        stop, target, hold = float(r["stop"]), float(r["target"]), int(r["hold_min"] or 30)
        window = after[after["timestamp"] < t0 + pd.Timedelta(minutes=hold)]
        window = window[window["timestamp"].dt.date == t0.date()]
        for _, c in window.iterrows():
            hit_stop = c["low"] <= stop if up else c["high"] >= stop
            hit_target = c["high"] >= target if up else c["low"] <= target
            if hit_stop:
                r.update(outcome="STOP", result_points=round(-abs(spot - stop), 2), closed_at=str(c["timestamp"])[:16])
                changed = True
                break
            if hit_target:
                r.update(outcome="TARGET", result_points=round(abs(target - spot), 2), closed_at=str(c["timestamp"])[:16])
                changed = True
                break
        else:
            ended = df["timestamp"].max() >= t0 + pd.Timedelta(minutes=hold) or df["timestamp"].max().date() > t0.date()
            if ended and not window.empty:
                last = window.iloc[-1]
                pts = (float(last["close"]) - spot) * (1 if up else -1)
                r.update(outcome="TIMEOUT", result_points=round(pts, 2), closed_at=str(last["timestamp"])[:16])
                changed = True
    if changed:
        _write(rows)


def summary():
    """Per style: signals, closed, target %, average points; plus the latest rows."""
    rows = _read()
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df["result_points"] = pd.to_numeric(df["result_points"], errors="coerce")
    closed = df[df["outcome"] != "OPEN"]
    stats = []
    for style, g in df.groupby("style"):
        c = closed[closed["style"] == style]
        wins = (c["result_points"] > 0).sum()
        stats.append({
            "style": style, "signals": len(g), "closed": len(c),
            "hit_target": int((c["outcome"] == "TARGET").sum()),
            "win_rate_pct": round(wins / len(c) * 100) if len(c) else None,
            "avg_points": round(c["result_points"].mean(), 1) if len(c) else None,
        })
    return {"stats": stats, "latest": df.tail(30).iloc[::-1]}
