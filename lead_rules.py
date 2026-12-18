"""
Price-action rules used by many Indian option buyers, applied on top of the
indicator reads:

  1. Yesterday's high / low / open / close as the key levels
     (a 5-min close beyond yesterday's high or low is a real signal; levels
     just ahead are likely ceilings / floors).
  2. Option premium confirmation from the at-the-money CALL and PUT 1-minute
     charts: for a call, the call premium should rise AND the put premium
     fall. Both rising usually means volatility (IV) is going up, not
     direction: the dicey case.
  3. Stops from the previous 5-min candle or the nearest support /
     resistance, with a minimum distance so normal noise doesn't hit them.
  4. Triangles on the 5-min chart: trade the breakout (a close outside the
     trendline), not the point where the lines meet.
  5. Expiry-day straddle ("jodi"): the cost of buying both the CALL and PUT
     and how far the index must move to profit.

All of these are evidence, not certainty.
"""

import numpy as np
import pandas as pd

import config


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


# ============================================================
# 1. Yesterday's levels
# ============================================================

def prev_day(daily, asof):
    """Yesterday's open / high / low / close from daily candles (the last completed day before asof)."""
    if daily is None or len(daily) == 0:
        return None
    df = daily.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    before = df[df["timestamp"].dt.date < pd.Timestamp(asof).date()]
    if before.empty:
        return None
    row = before.iloc[-1]
    return {
        "date": str(row["timestamp"].date()),
        "open": round(float(row["open"]), 2), "high": round(float(row["high"]), 2),
        "low": round(float(row["low"]), 2), "close": round(float(row["close"]), 2),
    }


def prev_day_points(pd_levels, close, up):
    """(points available, points earned, reasons, blockers, warnings) for yesterday's levels."""
    if not pd_levels or close is None:
        return 0, 0, [], [], []
    hi, lo = pd_levels["high"], pd_levels["low"]
    near = close * 0.0015
    r, b, w = [], [], []
    earned = 0

    if up:
        if close > hi:
            earned = 1
            r.append(f"5-min close is above yesterday's high ({hi:,.2f}): buyers took out the level.")
        elif hi - close <= near:
            w.append(f"Yesterday's high ({hi:,.2f}) is just above: a likely ceiling until a 5-min close above it.")
        if close < lo:
            b.append(f"Price is below yesterday's low ({lo:,.2f}): sellers are in control, so calls are against it.")
    else:
        if close < lo:
            earned = 1
            r.append(f"5-min close is below yesterday's low ({lo:,.2f}): sellers broke the level.")
        elif close - lo <= near:
            w.append(f"Yesterday's low ({lo:,.2f}) is just below: a likely floor until a 5-min close below it.")
        if close > hi:
            b.append(f"Price is above yesterday's high ({hi:,.2f}): buyers are in control, so puts are against it.")
    return 1, earned, r, b, w


# ============================================================
# 2. CALL / PUT premium confirmation (1-minute)
# ============================================================

PREMIUM_LOOKBACK = 5          # minutes
PREMIUM_MOVE_PCT = 1.0        # a premium "moved" if it changed at least this much


def _change(df, n=PREMIUM_LOOKBACK):
    if df is None or len(df) < n + 1:
        return None
    a, b = float(df["close"].iloc[-n - 1]), float(df["close"].iloc[-1])
    return (b / a - 1) * 100 if a > 0 else None


def premium_read(ce, pe):
    """How the ATM CALL and PUT premiums moved over the last few minutes."""
    c, p = _change(ce), _change(pe)
    if c is None or p is None:
        return None
    m = PREMIUM_MOVE_PCT
    if c >= m and p <= -m:
        state = "CALL_CONFIRMED"
    elif p >= m and c <= -m:
        state = "PUT_CONFIRMED"
    elif c >= m and p >= m:
        state = "BOTH_RISING"
    elif c <= -m and p <= -m:
        state = "BOTH_FALLING"
    else:
        state = "MIXED"
    return {"ce_change_pct": round(c, 2), "pe_change_pct": round(p, 2), "state": state, "minutes": PREMIUM_LOOKBACK}


def premium_points(read, up, strict):
    """strict=True (scalp): an unconfirmed premium move blocks; else it only warns."""
    if not read:
        return 0, 0, [], [], []
    c, p, s = read["ce_change_pct"], read["pe_change_pct"], read["state"]
    move = f"last {read['minutes']} min: CALL {c:+.1f}%, PUT {p:+.1f}%"
    r, b, w = [], [], []
    earned = 0
    want = "CALL_CONFIRMED" if up else "PUT_CONFIRMED"
    against = "PUT_CONFIRMED" if up else "CALL_CONFIRMED"

    if s == want:
        earned = 1
        r.append(f"Premiums confirm: {'CALL up and PUT down' if up else 'PUT up and CALL down'} ({move}).")
    elif s == "BOTH_RISING":
        (b if strict else w).append(
            f"Both premiums are rising ({move}): volatility is going up, not direction. Dicey for buyers."
        )
    elif s == against:
        b.append(f"Premiums point the other way ({move}).")
    elif s == "BOTH_FALLING":
        w.append(f"Both premiums are falling ({move}): time decay / a quiet market; moves may not pay.")
    else:
        (b if strict else w).append(
            f"Premiums don't confirm yet ({move}); wait for the {'CALL to rise and PUT to fall' if up else 'PUT to rise and CALL to fall'}."
        )
    return 1, earned, r, b, w


# ============================================================
# 3. Stops from the previous 5-min candle / nearest level
# ============================================================

def structure_stop(up, spot, prev_candle, levels, atr5, min_mult=0.5, max_mult=2.0):
    """
    Nearest sensible stop on the far side of the trade: the previous completed
    5-min candle's low (calls) / high (puts), or the nearest support /
    resistance. It must be at least min_mult x ATR away (noise) and at most
    max_mult x ATR (risk). Returns (stop, label) or None.
    """
    if not spot or not atr5:
        return None
    lo_d, hi_d = min_mult * atr5, max_mult * atr5
    cands = []
    if prev_candle is not None:
        cands.append(("the previous 5-min candle's " + ("low" if up else "high"),
                      _num(prev_candle["low"] if up else prev_candle["high"])))
    cands += [(n, _num(v)) for n, v in (levels or {}).items()]

    best = None
    for name, v in cands:
        if v is None:
            continue
        dist = spot - v if up else v - spot
        if lo_d <= dist <= hi_d and (best is None or dist < best[2]):
            best = (name, v, dist)
    if not best:
        return None
    # a little beyond the level so a touch doesn't trigger it
    buffer = 0.05 * atr5
    stop = best[1] - buffer if up else best[1] + buffer
    return round(stop, 2), best[0]


# ============================================================
# 4. Triangles on the 5-min chart
# ============================================================

def _swings(values, kind, w=2):
    idx = []
    for i in range(w, len(values) - w):
        win = values[i - w:i + w + 1]
        if (kind == "high" and values[i] == win.max()) or (kind == "low" and values[i] == win.min()):
            idx.append(i)
    return idx


def triangle(df5, lookback=40):
    """
    Converging trendlines through recent swing highs and lows.
    Returns None or {"type", "upper_now", "lower_now", "breakout": "UP"|"DOWN"|None,
    "near_apex": bool, "height", "measured_target"}.
    """
    if df5 is None or len(df5) < 20:
        return None
    d = df5.tail(lookback).reset_index(drop=True)
    hi, lo, cl = d["high"].to_numpy(float), d["low"].to_numpy(float), d["close"].to_numpy(float)
    last = len(d) - 1

    hs = [i for i in _swings(hi, "high") if i < last - 1][-3:]
    ls = [i for i in _swings(lo, "low") if i < last - 1][-3:]
    if len(hs) < 2 or len(ls) < 2:
        return None
    start = min(hs[0], ls[0])
    if last - start < 10:
        return None

    a_u, b_u = np.polyfit(hs, hi[hs], 1)
    a_l, b_l = np.polyfit(ls, lo[ls], 1)
    price = cl[-1]
    flat = price * 0.00005           # per 5-min bar, about 0.005% of price (~1.3 NIFTY points)
    gap_start = (a_u * start + b_u) - (a_l * start + b_l)
    gap_now = (a_u * last + b_u) - (a_l * last + b_l)
    if gap_start <= 0 or gap_now >= gap_start * 0.8 or a_u > flat or a_l < -flat:
        return None   # not converging, or a line slopes the wrong way

    if abs(a_u) <= flat and a_l > flat:
        kind = "Ascending"
    elif a_u < -flat and abs(a_l) <= flat:
        kind = "Descending"
    elif a_u < -flat and a_l > flat:
        kind = "Symmetrical"
    else:
        return None

    upper_prev, lower_prev = a_u * (last - 1) + b_u, a_l * (last - 1) + b_l
    upper_now, lower_now = a_u * last + b_u, a_l * last + b_l
    buf = price * 0.0003
    breakout = None
    if cl[-1] > upper_now + buf and cl[-2] <= upper_prev + buf:
        breakout = "UP"
    elif cl[-1] < lower_now - buf and cl[-2] >= lower_prev - buf:
        breakout = "DOWN"
    elif cl[-1] > upper_now + buf:
        breakout = "UP_EARLIER"
    elif cl[-1] < lower_now - buf:
        breakout = "DOWN_EARLIER"

    apex = (b_l - b_u) / (a_u - a_l) if a_u != a_l else None
    near_apex = bool(apex and (last - start) / max(apex - start, 1) > 0.85)
    height = gap_start
    target = (upper_now + height) if breakout in ("UP", "UP_EARLIER") else (
        (lower_now - height) if breakout in ("DOWN", "DOWN_EARLIER") else None)

    stamps = pd.to_datetime(d["timestamp"]) if "timestamp" in d else None
    chart = {}
    if stamps is not None:
        chart = {
            "t_start": str(stamps.iloc[start]), "t_last": str(stamps.iloc[last]),
            "upper_slope_min": float(a_u) / 5, "lower_slope_min": float(a_l) / 5,   # points per minute
        }
    return {
        **chart,
        "type": kind, "upper_now": round(float(upper_now), 2), "lower_now": round(float(lower_now), 2),
        "breakout": breakout, "near_apex": near_apex, "height": round(float(height), 2),
        "measured_target": round(float(target), 2) if target else None, "bars": int(last - start),
    }


def triangle_points(tri, up):
    if not tri:
        return 0, 0, [], [], []
    r, b, w = [], [], []
    earned = 0
    name = f"{tri['type'].lower()} triangle on the 5-min chart"
    a = "an" if name[0] in "aeiou" else "a"
    bo = tri["breakout"] or ""
    if bo == ("UP" if up else "DOWN"):
        earned = 1
        r.append(f"Breakout from {a} {name}: 5-min close {'above' if up else 'below'} "
                 f"{tri['upper_now'] if up else tri['lower_now']:,.2f}. Measured move to about {tri['measured_target']:,.2f}.")
    elif bo.startswith("UP" if up else "DOWN"):
        w.append(f"The {name} broke {'up' if up else 'down'} a few candles ago; part of the move may be done.")
    elif bo.startswith("DOWN" if up else "UP"):
        b.append(f"Price broke {'down' if up else 'up'} out of {a} {name}, against this trade.")
    else:
        w.append(f"Inside {a} {name} ({tri['lower_now']:,.2f} to {tri['upper_now']:,.2f}): "
                 "wait for a 5-min close outside it rather than buying inside.")
        if tri["near_apex"]:
            w.append("The triangle is near its point; breakouts there are less reliable.")
    return 1, earned, r, b, w


# ============================================================
# Putting the points together
# ============================================================

def apply(rec, up, close, ctx, strict):
    """
    Add the lead rules' points to a rec before it is finished. Returns the
    (extra max points, extra earned points). min points rise by 1 when two or
    more of these rules could be checked, so the bar to trade stays as high.
    """
    total = earned = 0
    for fn in (
        lambda: prev_day_points(ctx.get("prev_day"), close, up),
        lambda: premium_points(ctx.get("premium"), up, strict),
        lambda: triangle_points(ctx.get("triangle"), up),
    ):
        t, e, r, b, w = fn()
        total += t
        earned += e
        rec["reasons"] += r
        rec["blockers"] += b
        rec["warnings"] += w
    return total, earned


# ============================================================
# 5. Expiry-day straddle (jodi)
# ============================================================

def straddle(chain, spot, lot, long_term=None, day_stats=None):
    """Cost and break-evens of buying the ATM CALL and PUT, plus a one-strike-out strangle."""
    rows = chain.get("rows") if chain else None
    if rows is None or rows.empty or not spot:
        return None
    rows = rows.sort_values("strike").reset_index(drop=True)
    i = int((rows["strike"] - spot).abs().idxmin())
    atm = rows.iloc[i]
    ce, pe = _num(atm.get("ce_ltp")), _num(atm.get("pe_ltp"))
    if not ce or not pe:
        return None
    k = float(atm["strike"])
    cost = ce + pe
    out = {
        "expiry": chain.get("expiry"), "strike": k, "ce_symbol": atm.get("ce_symbol"), "pe_symbol": atm.get("pe_symbol"),
        "ce_ltp": round(ce, 2), "pe_ltp": round(pe, 2), "cost": round(cost, 2), "lot": lot,
        "lot_cost": round(cost * lot, 2),
        "breakeven_up": round(k + cost, 2), "breakeven_down": round(k - cost, 2),
        "move_needed": round(cost, 2), "move_needed_pct": round(cost / spot * 100, 2),
    }
    if 0 < i < len(rows) - 1:
        c2, p2 = _num(rows.iloc[i + 1].get("ce_ltp")), _num(rows.iloc[i - 1].get("pe_ltp"))
        if c2 and p2:
            out["strangle"] = {
                "ce_strike": float(rows.iloc[i + 1]["strike"]), "pe_strike": float(rows.iloc[i - 1]["strike"]),
                "ce_ltp": round(c2, 2), "pe_ltp": round(p2, 2), "cost": round(c2 + p2, 2),
                "lot_cost": round((c2 + p2) * lot, 2),
                "breakeven_up": round(float(rows.iloc[i + 1]["strike"]) + c2 + p2, 2),
                "breakeven_down": round(float(rows.iloc[i - 1]["strike"]) - c2 - p2, 2),
            }
    rng = _num((long_term or {}).get("avg_daily_range"))
    if rng and day_stats:
        left = max(rng - ((day_stats.get("high") or 0) - (day_stats.get("low") or 0)), 0)
        out["typical_range_left"] = round(left, 0)
    return out
