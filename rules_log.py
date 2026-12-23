"""
Track record of your lead's setups (marubozu, second dip, ...): every time one fires on live
data it is written to rules_log.csv with the index price, and 15 minutes later the dashboard
fills in how many points the index moved in the setup's direction.

After enough results, each setup's recent record is used to weigh it: a setup that has been
working lately is shown as a stronger reason, one that has been failing is shown as a caution.
"""

import csv
from pathlib import Path

import pandas as pd

PATH = Path(__file__).resolve().parent / "rules_log.csv"
FIELDS = ["time", "symbol", "rule", "side", "spot", "out_points", "won"]
HORIZON_MIN = 15
MIN_RESULTS = 20          # a setup is judged only after this many results...
WINDOW_DAYS = 45          # ...over the last 45 days
NAMES = {"second_dip": "Second-dip setup", "marubozu_5m": "5-min marubozu", "marubozu_15m": "15-min marubozu"}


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


def _fired(key, s):
    if not s or s.get("side") not in ("BULLISH", "BEARISH"):
        return False
    if key == "second_dip":
        return s.get("state") == "triggered"
    return s.get("ago") == 0           # marubozu: only on the candle that formed it


def record(symbol, setups, spot, asof):
    """Log setups that fired on this candle (once each)."""
    if spot is None:
        return
    rows = _read()
    t = pd.Timestamp(asof).strftime("%Y-%m-%d %H:%M")
    added = False
    for key, s in (setups or {}).items():
        if not _fired(key, s):
            continue
        stamp = s.get("at") or t[11:]
        when = f"{t[:10]} {stamp}"
        if any(r["symbol"] == symbol and r["rule"] == key and r["time"] == when for r in rows):
            continue
        rows.append({"time": when, "symbol": symbol, "rule": key, "side": s["side"],
                     "spot": round(float(spot), 2), "out_points": "", "won": ""})
        added = True
    if added:
        _write(rows)


def evaluate(symbol, one_min):
    """Fill in the index move 15 minutes after each logged setup."""
    if one_min is None or not len(one_min) or not PATH.exists():
        return
    rows = _read()
    m = one_min.copy()
    m["timestamp"] = pd.to_datetime(m["timestamp"])
    closes = m.set_index("timestamp")["close"]
    changed = False
    for r in rows:
        if r["symbol"] != symbol or r["out_points"] != "":
            continue
        target = pd.Timestamp(r["time"]) + pd.Timedelta(minutes=HORIZON_MIN)
        if target.time() > pd.Timestamp("15:30").time():
            r["out_points"], r["won"] = "skip", ""
            changed = True
            continue
        at = closes[(closes.index >= target - pd.Timedelta(minutes=1)) & (closes.index < target)]
        if len(at):
            pts = (float(at.iloc[-1]) - float(r["spot"])) * (1 if r["side"] == "BULLISH" else -1)
            r["out_points"], r["won"] = round(pts, 2), int(pts > 0)
            changed = True
    if changed:
        _write(rows)


def record_of(symbol, rule):
    """{"n", "win", "avg_points"} over the last WINDOW_DAYS, or None until MIN_RESULTS."""
    rows = [r for r in _read() if r["symbol"] == symbol and r["rule"] == rule and r["won"] in ("0", "1")]
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df["time"] = pd.to_datetime(df["time"])
    df = df[df["time"] >= df["time"].max() - pd.Timedelta(days=WINDOW_DAYS)]
    if len(df) < MIN_RESULTS:
        return None
    return {"n": int(len(df)), "win": round(float(df["won"].astype(int).mean()), 3),
            "avg_points": round(float(df["out_points"].astype(float).mean()), 2)}


def weigh(symbol, rule):
    """'strong' / 'weak' / None (not enough results yet, or in between) plus a short note."""
    r = record_of(symbol, rule)
    if not r:
        return None, ""
    note = (f"lately right {r['win'] * 100:.0f}% of {r['n']} times, "
            f"{'+' if r['avg_points'] >= 0 else '−'}{abs(r['avg_points']):.1f} pts avg in 15 min")
    if r["win"] >= 0.55 and r["avg_points"] > 0:
        return "strong", note
    if r["win"] < 0.45 or r["avg_points"] < 0:
        return "weak", note
    return None, note
