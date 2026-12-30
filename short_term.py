"""
Short-holding trade reads for option buyers who scalp.

    scalp_recommend()  ~1-10 minute holds, from 1-minute candles,
                       filtered by the 5-minute trend
    swing_recommend()  holds of up to ~30 minutes, from 5- and 15-minute
                       candles, with the 1-hour trend as a filter

Both return the same shape as options_advisor.recommend(), so the
dashboard, CLI and chat can show them the same way. Thresholds live in
config.py (SCALP_* and SWING_*).

These are untested on real money. Scalping option buys pays brokerage,
taxes and the bid-ask spread on every trade, so small wins can net to
losses. Paper-trade before using them.
"""

import pandas as pd

import config
import lead_rules
from indicators import compute_all
from options_advisor import contracts_for, summarise_chain


BULLISH = {"BULLISH", "STRONGLY_BULLISH"}
BEARISH = {"BEARISH", "STRONGLY_BEARISH"}


def _hhmm(text):
    h, m = text.split(":")
    return int(h), int(m)


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(v) else v


def _base(symbol, mode, chain):
    return {
        "symbol": symbol, "mode": mode, "action": "NO_TRADE", "direction": None,
        "confidence": "NONE", "points": 0, "max_points": 5,
        "reasons": [], "blockers": [], "warnings": [], "levels": None,
        "contract": None, "next_contract": None, "expiry_alert": None,
        "chain_summary": summarise_chain(chain), "hold": None,
    }


def _session_gate(now, start, stop, label, real_clock):
    """Blockers/warnings for the time of day (real data only)."""
    if not real_clock:
        return [], ["Time-of-day filters are off (synthetic data has no real session)."]

    now = pd.Timestamp(now)
    t = (now.hour, now.minute)
    if now.weekday() < 5 and _hhmm(config.MARKET_CLOSE) <= t < _hhmm(config.FNO_CLOSE):
        return [], [f"The index stopped at {config.MARKET_CLOSE} (shares close then); options trade until "
                    f"{config.FNO_CLOSE}. No new signals now: manage what's open."]
    if now.weekday() >= 5 or t < _hhmm(config.MARKET_OPEN) or t >= _hhmm(config.MARKET_CLOSE):
        return [], ["Market is closed; this is the read from the last completed candles."]
    if t < _hhmm(start):
        return [f"{label}s start after {start}; the first minutes are too jumpy."], []
    if t >= _hhmm(stop):
        return [f"No new {label.lower()}s after {stop}; too little session left."], []
    return [], []


def _finish(base, action, side, spot, levels, chain, next_chain, now, points):
    base["levels"] = levels
    base["points"] = points
    base["direction"] = "BULLISH" if side == "CE" else "BEARISH"

    if base["blockers"]:
        return base

    if points < base["min_points"]:
        base["blockers"].append(f"Evidence too thin: {points} of {base['max_points']} points, need {base['min_points']}.")
        return base

    base["action"] = action
    base["confidence"] = "HIGH" if points >= base["max_points"] else "MEDIUM" if points >= base["min_points"] + 1 else "LOW"

    chain_spot = float(chain["underlying_ltp"]) if chain and chain.get("underlying_ltp") else spot
    contract, next_contract, alert, extra = contracts_for(chain, next_chain, side, chain_spot, levels, now)
    base.update(contract=contract, next_contract=next_contract, expiry_alert=alert)
    base["warnings"] += extra
    return base


# ============================================================
# SCALP (1-minute)
# ============================================================

def scalp_recommend(symbol, one_min, frames, chain=None, next_chain=None, now=None, real_clock=True, ctx=None):
    base = _base(symbol, "scalp", chain)
    base["max_points"], base["min_points"] = 5, 3
    base["hold"] = f"about 1-{config.SCALP_MAX_HOLD_MIN} minutes"
    reasons, blockers, warnings = base["reasons"], base["blockers"], base["warnings"]

    if one_min is None or len(one_min) < 40:
        blockers.append("Not enough 1-minute candles yet for a scalp read.")
        return base

    df = compute_all(one_min.reset_index(drop=True))
    last = df.iloc[-1]
    prev = df.iloc[-1 - config.SCALP_BREAKOUT_LOOKBACK:-1]

    close = float(last["close"])
    ema9, ema21 = float(last["ema_fast"]), float(last["ema_slow"])
    vwap, rsi = float(last["vwap"]), float(last["rsi"])
    adx = float(last["adx"])
    atr1 = float(last["atr"]) or 1.0
    avg_name = "VWAP" if bool(last.get("vwap_volume_weighted", False)) else "today's average price"

    f5 = frames.get("5m")
    if f5 is not None and not f5.empty:
        f5 = f5[f5["close_time"] <= pd.Timestamp(now)]
    t5 = f5.iloc[-1] if f5 is not None and not f5.empty else None

    # ---- direction from 1-minute momentum ----
    if ema9 > ema21 and close > ema9:
        side, action, word = "CE", "BUY_CALL", "up"
    elif ema9 < ema21 and close < ema9:
        side, action, word = "PE", "BUY_PUT", "down"
    else:
        blockers.append("1-minute momentum is mixed (price and EMA 9/21 don't line up).")
        warnings += _session_gate(now, config.SCALP_START, config.SCALP_STOP, "Scalp", real_clock)[1]
        return base

    up = side == "CE"
    reasons.append(f"1-minute momentum points {word}: EMA 9 {'above' if up else 'below'} EMA 21 and price beyond EMA 9.")

    # ---- trigger: break of the last few candles ----
    hi, lo = float(prev["high"].max()), float(prev["low"].min())
    if (up and close > hi) or (not up and close < lo):
        reasons.append(
            f"Trigger: the last 1-minute candle closed {'above the high' if up else 'below the low'} "
            f"of the previous {config.SCALP_BREAKOUT_LOOKBACK} ({hi if up else lo:,.2f})."
        )
        points = 2
    else:
        blockers.append(
            f"No trigger yet: wait for a 1-minute close {'above' if up else 'below'} "
            f"{hi if up else lo:,.2f} (the last {config.SCALP_BREAKOUT_LOOKBACK} candles' {'high' if up else 'low'})."
        )
        points = 1

    # ---- filters ----
    if (up and close > vwap) or (not up and close < vwap):
        reasons.append(f"Price is on the right side of {avg_name} ({vwap:,.2f}).")
    else:
        blockers.append(f"Price is on the wrong side of {avg_name} ({vwap:,.2f}).")

    if t5 is not None:
        e5f, e5s = _num(t5["ema_fast"]), _num(t5["ema_slow"])
        if e5f is not None and e5s is not None:
            if (up and e5f > e5s) or (not up and e5f < e5s):
                reasons.append("The 5-minute trend agrees.")
                points += 1
            else:
                blockers.append("Against the 5-minute trend (EMA 9 vs 21).")

    if adx >= config.SCALP_MIN_ADX and ((up and last["plus_di"] > last["minus_di"]) or (not up and last["minus_di"] > last["plus_di"])):
        reasons.append(f"1-minute trend strength is real (ADX {adx:.0f}).")
        points += 1
    elif adx < config.SCALP_MIN_ADX:
        warnings.append(f"1-minute ADX is only {adx:.0f}; moves may stall.")

    if (up and rsi >= config.SCALP_RSI_STRETCH) or (not up and rsi <= 100 - config.SCALP_RSI_STRETCH):
        blockers.append(f"1-minute RSI {rsi:.0f} is stretched; scalping into exhaustion rarely pays.")
    elif (up and rsi >= 55) or (not up and rsi <= 45):
        points += 1

    # ---- yesterday's levels, premium confirmation, triangle ----
    if ctx:
        extra_max, extra = lead_rules.apply(base, up, close, ctx, strict=True)
        points += extra
        base["max_points"] += extra_max
        base["min_points"] += 1 if extra_max >= 2 else 0

    # ---- levels: previous 5-min candle / nearest level, else the last 3 one-minute candles ----
    found = lead_rules.structure_stop(up, close, (ctx or {}).get("prev5"), (ctx or {}).get("stop_levels"),
                                      atr1, min_mult=0.6, max_mult=3.0)
    if found:
        stop, basis = found
        risk = abs(close - stop)
        reasons.append(f"Stop just beyond {basis} ({stop:,.2f}).")
    else:
        swing = float(df["low"].iloc[-3:].min()) if up else float(df["high"].iloc[-3:].max())
        risk = abs(close - swing)
        risk = min(max(risk, 0.6 * atr1), 2.0 * atr1)
        stop = close - risk if up else close + risk
    target = close + config.SCALP_TARGET_R * risk if up else close - config.SCALP_TARGET_R * risk

    levels = {
        "spot": round(close, 2), "stop": round(stop, 2), "target": round(target, 2),
        "atr_15m": round(risk, 2), "risk_label": "Risk (to stop)",
    }
    # premium estimates use TARGET_ATR_MULT x risk; align with the scalp target
    levels["premium_target_mult"] = config.SCALP_TARGET_R

    warnings.append(
        f"Scalp: exit at the stop, the target, or after {config.SCALP_MAX_HOLD_MIN} minutes, whichever "
        "comes first. Costs and the bid-ask spread eat into small wins."
    )

    gate_b, gate_w = _session_gate(now, config.SCALP_START, config.SCALP_STOP, "Scalp", real_clock)
    blockers += gate_b
    warnings += gate_w

    return _finish(base, action, side, close, levels, chain, next_chain, now, points)


# ============================================================
# UP TO 30 MINUTES (5m / 15m, 1h filter)
# ============================================================

def swing_recommend(symbol, timeframes, frames, chain=None, next_chain=None, now=None, real_clock=True, day_stats=None, long_term=None, ctx=None):
    base = _base(symbol, "swing30", chain)
    base["max_points"], base["min_points"] = 6, 3
    base["hold"] = f"up to {config.SWING_MAX_HOLD_MIN} minutes"
    reasons, blockers, warnings = base["reasons"], base["blockers"], base["warnings"]

    tf5, tf15, tf1h = (timeframes.get(k) or {} for k in ("5m", "15m", "1h"))
    b5, b15, b1h = (str(t.get("bias", "NEUTRAL")) for t in (tf5, tf15, tf1h))

    def say(b):
        return b.replace("_", " ").lower()

    bull = (b5 in BULLISH and b15 in BULLISH) or (b5 in BULLISH and b15 == "NEUTRAL" and b1h in BULLISH)
    bear = (b5 in BEARISH and b15 in BEARISH) or (b5 in BEARISH and b15 == "NEUTRAL" and b1h in BEARISH)

    if bull:
        side, action, up = "CE", "BUY_CALL", True
    elif bear:
        side, action, up = "PE", "BUY_PUT", False
    else:
        blockers.append(f"5-minute ({say(b5)}) and 15-minute ({say(b15)}) trends don't agree on a direction.")
        warnings += _session_gate(now, config.SWING_START, config.SWING_STOP, "30-minute trade", real_clock)[1]
        return base

    reasons.append(f"5-minute trend is {say(b5)} and 15-minute is {say(b15)}.")
    points = 2

    close_now, vwap_now = _num(tf5.get("close")), _num(tf5.get("vwap"))
    prev_close = (day_stats or {}).get("prev_close")
    reversed_today = bool(prev_close and close_now and vwap_now) and (
        (not up and close_now < prev_close and close_now < vwap_now)
        or (up and close_now > prev_close and close_now > vwap_now)
    )

    if (up and b1h in BEARISH) or (not up and b1h in BULLISH):
        if reversed_today:
            reasons.append(
                f"Today has reversed: price is {'below' if not up else 'above'} yesterday's close "
                f"({prev_close:,.2f}) and today's average."
            )
            warnings.append(f"Counter to the 1-hour trend ({say(b1h)}); allowed because today has reversed. Keep it small.")
        else:
            blockers.append(f"Against the 1-hour trend ({say(b1h)}).")
    elif (up and b1h in BULLISH) or (not up and b1h in BEARISH):
        reasons.append(f"The 1-hour trend agrees ({say(b1h)}).")
        points += 1

    lt = (long_term or {}).get("trend")
    if lt == ("Uptrend" if up else "Downtrend"):
        reasons.append(f"The long-term trend (daily, about a year) agrees: {lt.lower()}.")
        points += 1
    elif lt in ("Uptrend", "Downtrend"):
        warnings.append(f"Against the long-term trend (daily): {lt.lower()}. Moves against it tend to be shorter.")

    adx5 = _num(tf5.get("adx"))
    if adx5 is not None and adx5 < config.SWING_MIN_ADX:
        blockers.append(f"5-minute trend strength is weak (ADX {adx5:.0f}); 30-minute moves need follow-through.")
    elif adx5 is not None:
        reasons.append(f"5-minute trend strength is real (ADX {adx5:.0f}).")
        points += 1

    close, vwap = _num(tf5.get("close")), _num(tf5.get("vwap"))
    if close and vwap:
        if (up and close > vwap) or (not up and close < vwap):
            reasons.append(f"Price is on the right side of today's average ({vwap:,.2f}).")
            points += 1
        else:
            blockers.append(f"Price is on the wrong side of today's average ({vwap:,.2f}).")

    rsi5 = _num(tf5.get("rsi"))
    if rsi5 is not None and ((up and rsi5 >= config.RSI_CHASE_LIMIT_LONG) or (not up and rsi5 <= config.RSI_CHASE_LIMIT_SHORT)):
        blockers.append(f"5-minute RSI {rsi5:.0f} is stretched; wait for a pullback.")

    summary = base["chain_summary"]
    if summary and summary.get("pcr") is not None:
        pcr = summary["pcr"]
        if (up and pcr <= config.PCR_SUPPORTS_PUT) or (not up and pcr >= config.PCR_SUPPORTS_CALL):
            warnings.append(f"Option-chain PCR {pcr} leans the other way.")

    # ---- yesterday's levels, premium confirmation, triangle ----
    if ctx:
        extra_max, extra = lead_rules.apply(base, up, close, ctx, strict=False)
        points += extra
        base["max_points"] += extra_max
        base["min_points"] += 1 if extra_max >= 2 else 0

    atr5 = _num(tf5.get("atr")) or 1.0
    spot = close or 0.0
    reward_r = config.SWING_TARGET_ATR / config.SWING_STOP_ATR
    found = lead_rules.structure_stop(up, spot, (ctx or {}).get("prev5"), (ctx or {}).get("stop_levels"),
                                      atr5, min_mult=0.5, max_mult=2.0)
    if found:
        stop, basis = found
        risk = abs(spot - stop)
        reasons.append(f"Stop just beyond {basis} ({stop:,.2f}).")
    else:
        risk = config.SWING_STOP_ATR * atr5
        stop = spot - risk if up else spot + risk
    target = spot + reward_r * risk if up else spot - reward_r * risk

    res = tf15.get("resistance") if up else tf15.get("support")
    if isinstance(res, (int, float)) and spot and 0 <= (res - spot if up else spot - res) < abs(target - spot):
        warnings.append(f"15-minute {'resistance' if up else 'support'} at {res:,.2f} sits before the target.")

    levels = {
        "spot": round(spot, 2), "stop": round(stop, 2), "target": round(target, 2),
        "atr_15m": round(risk, 2), "risk_label": "Risk (to stop)",
        "premium_target_mult": reward_r,
    }
    warnings.append(f"Exit at the stop, the target, or after {config.SWING_MAX_HOLD_MIN} minutes, whichever comes first.")

    gate_b, gate_w = _session_gate(now, config.SWING_START, config.SWING_STOP, "30-minute trade", real_clock)
    blockers += gate_b
    warnings += gate_w

    return _finish(base, action, side, spot, levels, chain, next_chain, now, points)
