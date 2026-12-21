"""
BTST (buy today, sell tomorrow): an overnight option buy, bought in the last
part of the session and exited after the next day's open. The bet is on the
next morning's gap.

Signals (each scored for the direction they point):
  1. Close location: where price sits in today's high-low range
  2. Last-hour move: price now vs an hour ago
  3. Today's change vs yesterday's official close
  4. Day trend (1-hour-weighted view)
  5. Long-term trend (daily, about a year)

History check: among the past year's days that closed the same way (same
direction, similar spot in the range), how often did the next day open in
that direction, and by how much. A BTST is only suggested when the signals
agree AND history supports it.
"""

import pandas as pd

import config
from options_advisor import contracts_for, summarise_chain


def _hhmm(text):
    h, m = text.split(":")
    return int(h), int(m)


def gap_history(daily, bullish, loc_threshold):
    """Next-day opening gaps after days that closed like today."""
    if daily is None or len(daily) < 40:
        return None

    d = daily.sort_values("timestamp").reset_index(drop=True)
    rng = (d["high"] - d["low"]).replace(0, pd.NA)
    loc = (d["close"] - d["low"]) / rng
    chg = d["close"] - d["close"].shift()
    gap = (d["open"].shift(-1) / d["close"] - 1) * 100

    if bullish:
        mask = (loc >= loc_threshold) & (chg > 0)
    else:
        mask = (loc <= 1 - loc_threshold) & (chg < 0)
    sample = gap[mask].dropna()
    if len(sample) < 8:
        return {"n": int(len(sample))}

    favourable = (sample > 0) if bullish else (sample < 0)
    fav = sample[favourable]
    return {
        "n": int(len(sample)),
        "hit_rate": round(float(favourable.mean()) * 100),
        "avg_fav_gap_pct": round(float(fav.abs().mean()), 2) if len(fav) else None,
        "avg_gap_pct": round(float(sample.mean()), 2),
        "avg_abs_gap_pct": round(float(sample.abs().mean()), 2),
        "worst_gap_pct": round(float(sample.min() if bullish else sample.max()), 2),
    }


def btst_recommend(symbol, one_min, daily, stats, overall, long_term,
                   chain=None, next_chain=None, now=None, real_clock=True):
    now = pd.Timestamp(now)
    base = {
        "symbol": symbol, "mode": "btst", "action": "NO_TRADE", "direction": None,
        "confidence": "NONE", "points": 0, "max_points": 6,
        "reasons": [], "blockers": [], "warnings": [], "levels": None,
        "contract": None, "next_contract": None, "expiry_alert": None,
        "chain_summary": summarise_chain(chain),
        "hold": "overnight; exit after tomorrow's open",
        "history": None,
    }
    reasons, blockers, warnings = base["reasons"], base["blockers"], base["warnings"]

    if not stats or not stats.get("high") or not stats.get("low"):
        blockers.append("No intraday data for today yet.")
        return base

    price, hi, lo = float(stats["last"]), float(stats["high"]), float(stats["low"])
    prev = stats.get("prev_close")
    loc = (price - lo) / (hi - lo) if hi > lo else 0.5

    # ---- score each signal: +1 bullish, -1 bearish, 0 neutral ----
    scores = {}
    scores["close location"] = 1 if loc >= config.BTST_LOC_THRESHOLD else -1 if loc <= 1 - config.BTST_LOC_THRESHOLD else 0

    hour_ago = None
    if one_min is not None and len(one_min) > 60:
        today = one_min[pd.to_datetime(one_min["timestamp"]).dt.date == now.date()]
        if len(today) > 60:
            hour_ago = float(today["close"].iloc[-61])
    if hour_ago:
        move = (price / hour_ago - 1) * 100
        scores["last hour"] = 1 if move > 0.05 else -1 if move < -0.05 else 0
    if prev:
        scores["today's change"] = 1 if price > prev else -1 if price < prev else 0

    bias = str((overall or {}).get("overall_bias", ""))
    scores["day trend"] = 1 if "BULL" in bias else -1 if "BEAR" in bias else 0
    lt = (long_term or {}).get("trend")
    scores["long-term trend"] = 1 if lt == "Uptrend" else -1 if lt == "Downtrend" else 0

    total = sum(scores.values())
    if abs(total) < config.BTST_MIN_AGREEMENT:
        blockers.append(
            f"Signals don't line up for an overnight trade ({sum(v > 0 for v in scores.values())} bullish, "
            f"{sum(v < 0 for v in scores.values())} bearish of {len(scores)})."
        )
        base["direction"] = "BULLISH" if total > 0 else "BEARISH" if total < 0 else None
        _time_note(now, real_clock, warnings)
        return base

    bullish = total > 0
    base["direction"] = "BULLISH" if bullish else "BEARISH"
    word = "bullish" if bullish else "bearish"
    for name, s in scores.items():
        if (s > 0) == bullish and s != 0:
            reasons.append(f"{name.capitalize()} is {word}.")
        elif s != 0:
            warnings.append(f"{name.capitalize()} points the other way.")
    reasons.insert(0, f"Closing in the {'top' if bullish else 'bottom'} {max(1, round((1 - loc if bullish else loc) * 100))}% of today's range.")
    points = min(abs(total), 5)

    # ---- history: what happened the next morning after similar days ----
    hist = gap_history(daily, bullish, config.BTST_LOC_THRESHOLD)
    base["history"] = hist
    if hist and hist.get("hit_rate") is not None:
        reasons.append(
            f"Past year: after {hist['n']} similar days, the next day opened "
            f"{'higher' if bullish else 'lower'} {hist['hit_rate']}% of the time "
            f"(average gap {hist['avg_gap_pct']:+.2f}%, worst {hist['worst_gap_pct']:+.2f}%)."
        )
        if hist["hit_rate"] < config.BTST_MIN_HIT_RATE:
            blockers.append(f"History doesn't support it: only {hist['hit_rate']}% of similar days gapped the right way.")
        elif hist["hit_rate"] >= 60:
            points += 1
    elif hist:
        warnings.append(f"Only {hist['n']} similar days in the past year; too few to judge.")
    else:
        warnings.append("No daily history available to check past gaps.")

    # ---- levels: tomorrow's open is what matters ----
    # Stop: beyond the afternoon's swing (last 45 min), not the whole day's high / low,
    # and never inside normal overnight gap noise (half the average gap)
    gap_pts = price * ((hist or {}).get("avg_abs_gap_pct") or 0.3) / 100
    swing = None
    if one_min is not None and len(one_min):
        t = one_min[pd.to_datetime(one_min["timestamp"]).dt.date == now.date()].tail(config.BTST_SWING_MIN)
        if len(t) >= 10:
            swing = float(t["low"].min()) if bullish else float(t["high"].max())
    if swing is None:
        swing = lo if bullish else hi
    buffer = 0.1 * gap_pts
    stop = swing - buffer if bullish else swing + buffer
    min_d = 0.5 * gap_pts
    if abs(price - stop) < min_d:
        stop = price - min_d if bullish else price + min_d
    stop = max(stop, lo) if bullish else min(stop, hi)     # never beyond today's high / low
    stop_name = (f"the last {config.BTST_SWING_MIN} minutes' {'low' if bullish else 'high'}"
                 if swing not in (lo, hi) else f"today's {'low' if bullish else 'high'}")
    # Target: the typical gap on past days that went the right way
    fav_gap = (hist or {}).get("avg_fav_gap_pct") or (hist or {}).get("avg_abs_gap_pct") or 0.3
    target = price * (1 + fav_gap / 100) if bullish else price * (1 - fav_gap / 100)
    risk_pts, reward_pts = abs(price - stop), abs(target - price)
    base["levels"] = {
        "spot": round(price, 2), "stop": round(stop, 2), "target": round(target, 2),
        "atr_15m": round(risk_pts, 2), "risk_label": f"Risk (to {stop_name})",
        "premium_target_mult": reward_pts / max(risk_pts, 1e-6),
        "reward_risk": round(reward_pts / max(risk_pts, 1e-6), 2),
    }
    if reward_pts < config.BTST_MIN_REWARD_RISK * risk_pts:
        blockers.append(
            f"Not worth it: the usual gap ({reward_pts:,.0f} points) is smaller than the risk to the stop "
            f"({risk_pts:,.0f} points). You'd need to be right far more often than history shows."
        )
    warnings.append(
        f"Plan: exit after tomorrow's open (09:15-09:30). If it opens {'below' if bullish else 'above'} "
        f"{stop:,.2f} ({stop_name}), exit at once. A gap can open straight past the stop, so the loss can be bigger; "
        "size for the worst gap."
    )

    if now.weekday() == 4:
        warnings.append("It's Friday: holding over the weekend costs three days of time decay and adds weekend news risk.")

    base["points"] = points
    _time_note(now, real_clock, warnings, blockers)
    if real_clock and (now.hour, now.minute) < _hhmm(config.BTST_START) and not blockers:
        blockers.append(f"Building: leaning {'call' if bullish else 'put'} so far, but BTST is decided after "
                        f"{config.BTST_START}. A late move can still change it.")

    if blockers:
        return base
    if points < config.BTST_MIN_POINTS:
        blockers.append(f"Evidence too thin: {points} of 6 points, need {config.BTST_MIN_POINTS}.")
        return base

    base["action"] = "BUY_CALL" if bullish else "BUY_PUT"
    base["confidence"] = "HIGH" if points >= 5 else "MEDIUM" if points >= 4 else "LOW"

    # ---- contract: never one that expires today or tomorrow ----
    use_chain, use_next = chain, None
    exp = (chain or {}).get("expiry")
    if exp and (pd.Timestamp(str(exp)[:10]).date() - now.date()).days <= 1:
        use_chain = next_chain
        if next_chain is None:
            warnings.append("The nearest expiry is today or tomorrow and the next expiry wasn't loaded; no contract suggested.")
    spot = float(chain["underlying_ltp"]) if chain and chain.get("underlying_ltp") else price
    contract, _, _, extra = contracts_for(use_chain, use_next, "CE" if bullish else "PE", spot, base["levels"], now)
    base["contract"] = contract
    warnings += [w for w in extra if "next expiry" not in w.lower()]
    if contract:
        contract["why"] = "Later expiry so overnight time decay hurts less."
        lot = config.SYMBOLS.get(symbol, {}).get("lot_size", 1)
        prem, d = contract.get("ltp"), contract.get("delta")
        if isinstance(prem, (int, float)) and isinstance(d, (int, float)):
            lose = min(abs(d) * risk_pts, prem) * lot
            win = abs(d) * reward_pts * lot
            reasons.append(f"Per lot: about +₹{win:,.0f} if the usual gap comes, about −₹{lose:,.0f} at the stop "
                           "(more if it gaps past it), before charges.")
    return base


def _time_note(now, real_clock, warnings, blockers=None):
    if not real_clock:
        warnings.append("Time-of-day check is off (synthetic data).")
        return
    t = (now.hour, now.minute)
    if t < _hhmm(config.BTST_START):
        warnings.append(f"BTST is decided near the close: best checked between {config.BTST_START} and {config.BTST_STOP}. "
                        "This read can change before then.")
    elif t >= _hhmm(config.BTST_STOP) and blockers is not None and t < _hhmm(config.MARKET_CLOSE):
        warnings.append(f"After {config.BTST_STOP}: the last minutes are volatile and you may not get a fill near this price.")
    elif t >= _hhmm(config.MARKET_CLOSE):
        warnings.append("Market is closed: this is how today closed, for planning only.")
