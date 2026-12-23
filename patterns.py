"""
Candle setups the lead trades on.

1. Marubozu ("morri bojo"): a candle that is almost all body, with little or no wick, and
   bigger than usual. Buyers (green) or sellers (red) were in control from open to close,
   so the move often carries on. Checked on closed 5-min and 15-min index candles.

2. Second dip: in an uptrend, don't buy the first dip. Wait for a real pullback (dip 1),
   a bounce, and a SECOND pullback that holds above dip 1's low; enter when a 1-min candle
   breaks the previous candle's high after dip 2. Dips are swings of at least about one
   5-min candle's size (zig-zag), not single red candles. Mirror for a downtrend.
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


def _swings(hi, lo, threshold):
    """
    Zig-zag swing points: a new swing only when price turns by at least `threshold` points,
    so single red / green candles and small wiggles don't count as dips or bounces.
    Returns [(index, price, "H"/"L"), ...] oldest first; the last one may still be forming.
    """
    piv, direction = [], 0
    ext_i, ext_p = 0, hi[0]
    lo_i, lo_p = 0, lo[0]
    for i in range(1, len(hi)):
        if direction >= 0:                       # looking for a swing high
            if hi[i] >= ext_p:
                ext_i, ext_p = i, hi[i]
            elif ext_p - lo[i] >= threshold:     # turned down by enough: the high is a swing high
                piv.append((ext_i, ext_p, "H"))
                direction, lo_i, lo_p = -1, i, lo[i]
        if direction < 0:                        # looking for a swing low
            if lo[i] <= lo_p:
                lo_i, lo_p = i, lo[i]
            elif hi[i] - lo_p >= threshold:      # turned up by enough: the low is a swing low
                piv.append((lo_i, lo_p, "L"))
                direction, ext_i, ext_p = 1, i, hi[i]
    # the current, unfinished swing
    piv.append((ext_i, ext_p, "H") if direction >= 0 else (lo_i, lo_p, "L"))
    return piv


def second_dip(one_min, trend_hint=0, bars=90):
    """
    Second-dip entry on 1-min candles, counted on real swings (zig-zag), not single candles.
      Uptrend:  swing high -> DIP 1 (a pullback of at least ~1 five-min candle's size)
                -> bounce -> DIP 2 that holds ABOVE dip 1's low -> entry when a 1-min candle
                breaks the previous candle's high after dip 2.
      Downtrend: the mirror (two rallies, the second staying below the first's high).
    Returns {"side", "state": "triggered"/"waiting", "entry", "stop", "target", "at", "ago", "text"} or None.
    """
    if one_min is None or len(one_min) < 40:
        return None
    d = one_min.tail(bars).reset_index(drop=True)
    hi, lo = d["high"].to_numpy(float), d["low"].to_numpy(float)
    ts = d["timestamp"].astype(str).str[11:16].to_numpy() if "timestamp" in d else [""] * len(d)
    atr1 = float(_atr(one_min.tail(150)).iloc[-1] or 0) or float(np.mean(hi - lo))
    # Trend from the slower picture (50-candle average over the last 30 minutes), so the dips
    # themselves don't flip it
    c = one_min["close"].astype(float).tail(150)
    ema = c.ewm(span=50, adjust=False).mean()
    slope = float(ema.iloc[-1] - ema.iloc[-31]) if len(ema) > 31 else 0.0
    trend = 1 if slope > 1.5 * atr1 else -1 if slope < -1.5 * atr1 else trend_hint
    if trend == 0:
        return None
    thr = max(2.2 * atr1, 1e-6)                  # about one 5-min candle: a real dip, not a wiggle
    if trend < 0:                                # mirror a downtrend so one routine handles both
        hi, lo = -lo, -hi
    piv = _swings(hi, lo, thr)
    sign = 1 if trend > 0 else -1
    fmt = lambda x: f"{sign * x:,.2f}"
    names = ("dip", "bounce", "high", "low", "above", "below", "buy-side (call)", "Buy") if trend > 0 else \
            ("rally", "drop", "low", "high", "below", "above", "sell-side (put)", "Put")

    # Need: ... H0, L1 (dip 1), H1 (bounce), L2 (dip 2, higher than L1), then the break
    lows = [k for k, p in enumerate(piv) if p[2] == "L"]
    if len(lows) >= 2:
        k2 = lows[-1]
        k1 = lows[-2]
        if k1 >= 1 and k2 == k1 + 2 and piv[k1 + 1][2] == "H" and piv[k1 - 1][2] == "H":
            h0, l1, h1, l2 = piv[k1 - 1], piv[k1], piv[k1 + 1], piv[k2]
            if l2[1] > l1[1] and h0[1] - l1[1] >= thr and h1[1] - l2[1] >= 0.5 * thr:
                # entry: first candle after dip 2's low that breaks the previous candle's high
                for i in range(l2[0] + 1, len(hi)):
                    if lo[i] < l1[1]:
                        break                    # fell through dip 1: setup failed
                    if hi[i] > hi[i - 1]:
                        ago = len(hi) - 1 - i
                        if ago < SETUP_FRESH_BARS:
                            entry, stop = hi[i - 1], l2[1] - 0.1 * atr1
                            return {
                                "side": "BULLISH" if trend > 0 else "BEARISH", "state": "triggered",
                                "entry": round(sign * entry, 2), "stop": round(sign * stop, 2),
                                "target": round(sign * h1[1], 2), "at": ts[i], "ago": ago,
                                "text": (f"Second {names[0]} done: price made a {names[2]} at {fmt(h0[1])}, "
                                         f"{names[0]} 1 to {fmt(l1[1])}, {names[1]} to {fmt(h1[1])}, then {names[0]} 2 "
                                         f"held at {fmt(l2[1])} ({names[4]} {names[0]} 1). The 1-min broke {fmt(entry)} at "
                                         f"{ts[i]}: {names[6]} entry for the next ~15 min. Stop {names[5]} {fmt(stop)}, "
                                         f"first target {fmt(h1[1])}."),
                            }
                        break
    # Waiting: dip 1 and its bounce are done, price is in dip 2 and still above dip 1's low
    if len(piv) >= 4 and piv[-1][2] == "L" and piv[-2][2] == "H" and piv[-3][2] == "L" and piv[-4][2] == "H":
        h0, l1, h1, cur = piv[-4], piv[-3], piv[-2], piv[-1]
        if h0[1] - l1[1] >= thr and cur[1] > l1[1] and h1[1] - cur[1] >= 0.3 * thr:
            return {"side": "BULLISH" if trend > 0 else "BEARISH", "state": "waiting", "entry": None,
                    "stop": round(sign * l1[1], 2), "target": round(sign * h1[1], 2), "at": "", "ago": None,
                    "text": (f"{'Uptrend' if trend > 0 else 'Downtrend'}: {names[0]} 1 bottomed at {fmt(l1[1])}, "
                             f"bounced to {fmt(h1[1])}, and {names[0]} 2 is under way (now {fmt(cur[1])}). "
                             f"Wait for it to hold {names[4]} {fmt(l1[1])}, then enter when a 1-min candle breaks the "
                             f"previous candle's {names[2] if trend > 0 else 'low'}.")}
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
