"""
Candle setups the lead trades on.

1. Marubozu ("morri bojo"): a candle that is almost all body, with little or no wick, and
   bigger than usual. Buyers (green) or sellers (red) were in control from open to close,
   so the move often carries on. Checked on closed 5-min and 15-min index candles.

2. Second dip (second entry, "H2 / L2"): in an uptrend, don't buy the first dip. Wait for
   price to dip, bounce, dip a SECOND time while holding above the first dip's low, and then
   break above the bounce: that break is the entry. Mirror for a downtrend (second rally).
   Read on 1-min candles; it usually drives the next ~15 minutes.
"""
import numpy as np
import pandas as pd

BODY_MIN = 0.85      # body at least 85% of the candle's range
WICK_MAX = 0.08      # each wick at most 8% of the range
SIZE_MIN = 1.0       # range at least 1x the average range (ATR) of that timeframe
SETUP_FRESH_BARS = 5 # a second-dip entry counts as "just triggered" for 5 one-minute bars


def _atr(df, n=14):
    h, l, c = df["high"], df["low"], df["close"]
    tr = pd.concat([h - l, (h - c.shift(1)).abs(), (l - c.shift(1)).abs()], axis=1).max(axis=1)
    return tr.rolling(n, min_periods=5).mean()


def marubozu(df, tf, look=3):
    """
    Most recent marubozu among the last `look` closed candles of `df` (oldest first).
    Returns {"side": "BULLISH"/"BEARISH", "tf", "at", "body_pct", "size_x", "high", "low", "ago"} or None.
    """
    if df is None or len(df) < 20:
        return None
    d = df.tail(60).reset_index(drop=True).copy()
    d["atr"] = _atr(d)
    for i in range(len(d) - 1, max(len(d) - 1 - look, 0), -1):
        o, h, l, c, a = (float(d.at[i, k]) for k in ("open", "high", "low", "close", "atr"))
        rng = h - l
        if rng <= 0 or not np.isfinite(a) or a <= 0:
            continue
        body = abs(c - o)
        up_w = h - max(o, c)
        lo_w = min(o, c) - l
        if body / rng >= BODY_MIN and up_w / rng <= WICK_MAX and lo_w / rng <= WICK_MAX and rng >= SIZE_MIN * a:
            ts = d.at[i, "timestamp"] if "timestamp" in d else None
            return {"side": "BULLISH" if c > o else "BEARISH", "tf": tf,
                    "at": str(ts)[11:16] if ts is not None else "", "ago": len(d) - 1 - i,
                    "body_pct": round(body / rng * 100), "size_x": round(rng / a, 1),
                    "high": round(h, 2), "low": round(l, 2)}
    return None


def _trend(df):
    """+1 up, -1 down, 0 unclear: 20-EMA slope and price on the right side of it."""
    c = df["close"]
    ema = c.ewm(span=20, adjust=False).mean()
    slope = ema.iloc[-1] - ema.iloc[-6]
    if slope > 0 and c.iloc[-1] > ema.iloc[-1]:
        return 1
    if slope < 0 and c.iloc[-1] < ema.iloc[-1]:
        return -1
    return 0


def second_dip(one_min, trend_hint=0, bars=45):
    """
    Second-entry setup on 1-min candles.
      Uptrend: after a swing high, count each bar whose high breaks the previous bar's high
      during the pullback: the 1st is H1 (first dip done), the 2nd is H2 (second dip done = entry).
      The second dip must hold above the first dip's low. A new swing high resets the count.
    Returns
      {"side": "BULLISH"/"BEARISH", "state": "triggered"/"waiting",
       "entry", "stop", "target", "at", "ago", "text"} or None.
    """
    if one_min is None or len(one_min) < 30:
        return None
    d = one_min.tail(bars).reset_index(drop=True)
    trend = _trend(one_min.tail(120)) or trend_hint
    if trend == 0:
        return None
    hi, lo = d["high"].to_numpy(float), d["low"].to_numpy(float)
    ts = d["timestamp"].astype(str).str[11:16].to_numpy() if "timestamp" in d else [""] * len(d)
    atr = float(_atr(one_min.tail(120)).iloc[-1] or 0) or float(np.mean(hi - lo))

    if trend > 0:
        swing, count, dip1_low, cur_low, last, pulling = hi[0], 0, None, lo[0], None, False
        for i in range(1, len(d)):
            if hi[i] > swing:                    # new high: trend resumed, start again
                swing, count, dip1_low, cur_low, pulling = hi[i], 0, None, lo[i], False
                continue
            cur_low = min(cur_low, lo[i])
            if hi[i] < hi[i - 1]:                # a lower high: price is dipping
                pulling = True
            elif hi[i] > hi[i - 1] and pulling:  # breaks the previous bar's high after a dip: that dip ended
                pulling = False
                if count == 0:
                    count, dip1_low = 1, cur_low
                    cur_low = lo[i]
                elif count == 1 and cur_low > dip1_low - 0.1 * atr:
                    count = 2
                    last = {"i": i, "entry": hi[i - 1], "stop": min(cur_low, dip1_low), "target": swing}
        if last and len(d) - 1 - last["i"] < SETUP_FRESH_BARS:
            ago = len(d) - 1 - last["i"]
            return {"side": "BULLISH", "state": "triggered", "entry": round(last["entry"], 2),
                    "stop": round(last["stop"] - 0.1 * atr, 2), "target": round(last["target"], 2),
                    "at": ts[last["i"]], "ago": ago,
                    "text": (f"Second dip done: after two pullbacks the 1-min broke above {last['entry']:,.2f} "
                             f"at {ts[last['i']]}. Buy-side setup for the next ~15 min; stop below "
                             f"{last['stop'] - 0.1 * atr:,.2f}, first target the recent high {last['target']:,.2f}.")}
        if count == 1:
            return {"side": "BULLISH", "state": "waiting", "entry": None, "stop": round(dip1_low, 2),
                    "target": round(swing, 2), "at": "", "ago": None,
                    "text": (f"Uptrend, first dip done (low {dip1_low:,.2f}). Wait for the second dip to hold "
                             f"above it, then enter when the 1-min breaks the previous candle's high.")}
        return None

    swing, count, dip1_high, cur_high, last, pulling = lo[0], 0, None, hi[0], None, False
    for i in range(1, len(d)):
        if lo[i] < swing:
            swing, count, dip1_high, cur_high, pulling = lo[i], 0, None, hi[i], False
            continue
        cur_high = max(cur_high, hi[i])
        if lo[i] > lo[i - 1]:
            pulling = True
        elif lo[i] < lo[i - 1] and pulling:
            pulling = False
            if count == 0:
                count, dip1_high = 1, cur_high
                cur_high = hi[i]
            elif count == 1 and cur_high < dip1_high + 0.1 * atr:
                count = 2
                last = {"i": i, "entry": lo[i - 1], "stop": max(cur_high, dip1_high), "target": swing}
    if last and len(d) - 1 - last["i"] < SETUP_FRESH_BARS:
        ago = len(d) - 1 - last["i"]
        return {"side": "BEARISH", "state": "triggered", "entry": round(last["entry"], 2),
                "stop": round(last["stop"] + 0.1 * atr, 2), "target": round(last["target"], 2),
                "at": ts[last["i"]], "ago": ago,
                "text": (f"Second rally done: after two bounces the 1-min broke below {last['entry']:,.2f} "
                         f"at {ts[last['i']]}. Sell-side (put) setup for the next ~15 min; stop above "
                         f"{last['stop'] + 0.1 * atr:,.2f}, first target the recent low {last['target']:,.2f}.")}
    if count == 1:
        return {"side": "BEARISH", "state": "waiting", "entry": None, "stop": round(dip1_high, 2),
                "target": round(swing, 2), "at": "", "ago": None,
                "text": (f"Downtrend, first bounce done (high {dip1_high:,.2f}). Wait for the second bounce to stay "
                         f"below it, then enter when the 1-min breaks the previous candle's low.")}
    return None


def apply(rec, setups):
    """Add setup agreement / disagreement to a buy suggestion."""
    if not rec or rec.get("action") not in ("BUY_CALL", "BUY_PUT"):
        return
    want = "BULLISH" if rec["action"] == "BUY_CALL" else "BEARISH"
    for key, s in (setups or {}).items():
        if not s or (key == "second_dip" and s.get("state") != "triggered"):
            continue
        name = {"second_dip": "Second-dip setup", "marubozu_5m": "5-min marubozu",
                "marubozu_15m": "15-min marubozu"}.get(key, key)
        try:
            import rules_log
            weight, note = rules_log.weigh(rec.get("symbol") or "", key)
        except Exception:
            weight, note = None, ""
        if s["side"] == want and weight == "weak":
            rec.setdefault("warnings", []).append(f"{name} agrees, but it hasn't been working ({note}).")
        elif s["side"] == want:
            rec.setdefault("reasons", []).append(
                f"{name} agrees ({s['side'].lower()})" + (f"; {note}" if note else "") + ".")
        else:
            rec.setdefault("warnings", []).append(
                f"{name} points the other way ({s['side'].lower()}); be careful with this entry.")
