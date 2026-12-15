"""
Opening mode: a CALL / PUT / NO-TRADE read for the first minutes of the
session (09:15 to OPENING_MODE_UNTIL), when the regular 5m / 15m / 1h rules
have no candles from today yet.

Method: opening range breakout on 1-minute candles.

  1. Opening range = high / low of the first OPENING_RANGE_MINUTES (09:15-09:20).
  2. CALL when price has closed above the range high for
     OPENING_CONFIRM_CANDLES one-minute candles in a row, is above today's
     average price (VWAP, or TWAP for an index), and yesterday's 1-hour
     trend is not bearish. PUT is the mirror image.
  3. Stop at the other side of the range; target at OPENING_TARGET_R times
     that risk.

This is faster but noisier than the regular rules: opening moves often fake
out. It returns the same shape as options_advisor.recommend() so the
dashboard, CLI and chat can show it the same way.
"""

import pandas as pd

import config
from options_advisor import contracts_for, summarise_chain


BULLISH = {"BULLISH", "STRONGLY_BULLISH"}
BEARISH = {"BEARISH", "STRONGLY_BEARISH"}


def _hhmm(text):
    h, m = text.split(":")
    return int(h), int(m)


def in_opening_window(now) -> bool:
    now = pd.Timestamp(now)
    if now.weekday() >= 5:
        return False
    t = (now.hour, now.minute)
    return _hhmm(config.MARKET_OPEN) <= t < _hhmm(config.OPENING_MODE_UNTIL)


def opening_recommend(symbol, one_min, overall, chain=None, next_chain=None, now=None, prev_close=None):
    now = pd.Timestamp(now)
    reasons, blockers, warnings = [], [], [
        "Opening mode: based on 1-minute candles and the opening range. Faster but less "
        f"reliable than the regular signal, which takes over at {config.OPENING_MODE_UNTIL}."
    ]

    df = one_min.copy() if one_min is not None else pd.DataFrame()
    if not df.empty:
        df["timestamp"] = pd.to_datetime(df["timestamp"])

    today = df[df["timestamp"].dt.date == now.date()] if not df.empty else df
    before = df[df["timestamp"].dt.date < now.date()] if not df.empty else df

    if prev_close is None:
        prev_close = float(before["close"].iloc[-1]) if not before.empty else None
    tf1h = overall.get("timeframes", {}).get("1h", {}) if overall else {}
    bias_1h = str(tf1h.get("bias", "NEUTRAL"))

    base = {
        "symbol": symbol, "action": "NO_TRADE", "direction": None, "confidence": "NONE",
        "points": 0, "reasons": reasons, "blockers": blockers, "warnings": warnings,
        "levels": None, "contract": None, "next_contract": None, "expiry_alert": None,
        "chain_summary": summarise_chain(chain), "mode": "opening",
    }

    n_range = config.OPENING_RANGE_MINUTES
    if len(today) < n_range:
        blockers.append(
            f"Waiting for the first {n_range} minutes to set the opening range "
            f"({len(today)} of {n_range} one-minute candles so far)."
        )
        if prev_close and not today.empty:
            gap = (float(today["open"].iloc[0]) - prev_close) / prev_close * 100
            warnings.append(f"Opened {gap:+.2f}% versus yesterday's close ({prev_close:,.2f}).")
        return base

    rng = today.iloc[:n_range]
    or_high, or_low = float(rng["high"].max()), float(rng["low"].min())
    price = float(today["close"].iloc[-1])

    typical = (today["high"] + today["low"] + today["close"]) / 3
    vol = pd.to_numeric(today.get("volume", 0), errors="coerce").fillna(0)
    avg = float((typical * vol).sum() / vol.sum()) if vol.sum() > 0 else float(typical.mean())
    avg_name = "VWAP" if vol.sum() > 0 else "today's average price"

    gap_text = ""
    if prev_close:
        gap = (float(today["open"].iloc[0]) - prev_close) / prev_close * 100
        gap_text = f"Gap {gap:+.2f}% from yesterday's close ({prev_close:,.2f})."
        if abs(gap) >= config.OPENING_BIG_GAP_PCT:
            warnings.append(f"{gap_text} Big gaps often partly fill in the first hour.")
        else:
            reasons.append(gap_text)

    reasons.append(f"Opening range {or_low:,.2f} – {or_high:,.2f}; price now {price:,.2f}.")

    k = config.OPENING_CONFIRM_CANDLES
    after = today.iloc[n_range:]
    last_k = after["close"].tail(k)
    above = len(last_k) == k and (last_k > or_high).all()
    below = len(last_k) == k and (last_k < or_low).all()

    if above:
        direction, side, action = "BULLISH", "CE", "BUY_CALL"
    elif below:
        direction, side, action = "BEARISH", "PE", "BUY_PUT"
    else:
        if or_low <= price <= or_high:
            blockers.append("Price is still inside the opening range; no breakout yet.")
        else:
            blockers.append(f"Breakout not confirmed yet: needs {k} one-minute closes beyond the range.")
        return base

    reasons.append(
        f"Price closed {'above the range high' if above else 'below the range low'} "
        f"for {k} one-minute candles in a row."
    )
    points = 2

    if (above and price > avg) or (below and price < avg):
        reasons.append(f"Price is on the right side of {avg_name} ({avg:,.2f}).")
        points += 1
    else:
        blockers.append(f"Price is on the wrong side of {avg_name} ({avg:,.2f}) for this breakout.")

    gap_fade = bool(prev_close) and (
        (below and float(today["open"].iloc[0]) > prev_close and price < prev_close)
        or (above and float(today["open"].iloc[0]) < prev_close and price > prev_close)
    )

    if (above and bias_1h in BEARISH) or (below and bias_1h in BULLISH):
        if gap_fade:
            reasons.append(
                f"Gap fade: the gap {'up' if below else 'down'} has failed and price is back "
                f"{'below' if below else 'above'} yesterday's close ({prev_close:,.2f})."
            )
            warnings.append(
                f"Counter to yesterday's 1-hour trend ({bias_1h.replace('_', ' ').lower()}); "
                "allowed because today's open has already reversed. Keep it small."
            )
        else:
            blockers.append(f"Breakout goes against yesterday's 1-hour trend ({bias_1h.replace('_', ' ').lower()}).")
    elif (above and bias_1h in BULLISH) or (below and bias_1h in BEARISH):
        reasons.append(f"In line with yesterday's 1-hour trend ({bias_1h.replace('_', ' ').lower()}).")
        points += 1

    stop = or_low if above else or_high
    risk = abs(price - stop)
    target = price + config.OPENING_TARGET_R * risk if above else price - config.OPENING_TARGET_R * risk

    atr15 = (overall.get("timeframes", {}).get("15m", {}) or {}).get("atr") if overall else None
    if isinstance(atr15, (int, float)) and risk > 1.5 * atr15:
        warnings.append(f"The opening range is wide ({risk:,.0f} points of risk); consider a smaller size.")

    levels = {
        "spot": round(price, 2),
        "stop": round(stop, 2),
        "target": round(target, 2),
        "atr_15m": round(risk, 2),          # used for premium stop/target estimates
        "risk_label": "Risk (to stop)",
    }

    base.update(direction=direction, levels=levels, points=points)

    if blockers:
        return base

    base["action"] = action
    base["confidence"] = "MEDIUM" if points >= 4 else "LOW"

    spot = float(chain["underlying_ltp"]) if chain and chain.get("underlying_ltp") else price
    contract, next_contract, alert, extra = contracts_for(chain, next_chain, side, spot, levels, now)
    base.update(contract=contract, next_contract=next_contract, expiry_alert=alert)
    warnings += extra
    return base
