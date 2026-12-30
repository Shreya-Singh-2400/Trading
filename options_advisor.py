"""
CALL / PUT / NO-TRADE advisor for NIFTY and BANKNIFTY options.

Turns the deterministic multi-timeframe view into an option-buying
suggestion. Every decision is rule-based and traceable; the LLM never
decides anything here.

How it decides
--------------
1. Direction comes ONLY from the multi-timeframe overall bias
   (bullish -> CALL, bearish -> PUT, neutral -> NO TRADE).
2. Hard gates block the trade (any one is enough):
     - 15m/5m do not confirm the 1h direction
     - timeframes or market structures directly conflict
     - weak trend (low ADX): option buyers bleed premium in ranges
     - 5m RSI stretched in the trade direction (don't chase)
     - time of day (real data only): first 15 min, last ~45 min
3. Confidence points from confirmation quality and the option chain
   (PCR, nearby OI walls). Below MIN_CONFIDENCE_POINTS -> NO TRADE.
   The option chain can lower or raise confidence, never flip direction.
4. A suggested contract (nearest expiry, |delta| near TARGET_DELTA, liquid)
   plus ATR-based levels on the underlying.

This is decision support, not financial advice. Backtest and paper-trade
before risking money; option buyers can lose the entire premium.
"""

from datetime import datetime

import pandas as pd

import config


BULLISH_BIASES = {"BULLISH", "STRONGLY_BULLISH"}
BEARISH_BIASES = {"BEARISH", "STRONGLY_BEARISH"}


def _hhmm(text):
    hours, minutes = text.split(":")
    return int(hours), int(minutes)


def _num(value, digits=2):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if pd.isna(value):
        return None
    return round(value, digits)


# ============================================================
# OPTION CHAIN SUMMARY
# ============================================================

def summarise_chain(chain, spot=None):
    """PCR, OI walls and ATM IV from a normalised chain (see data_provider)."""

    if not chain:
        return None

    rows = chain.get("rows")
    if rows is None or rows.empty:
        return None

    spot = chain.get("underlying_ltp") or spot
    if not spot:
        return None
    spot = float(spot)

    rows = rows.copy()
    atm_index = (rows["strike"] - spot).abs().idxmin()
    atm_strike = float(rows.loc[atm_index, "strike"])

    window = config.OI_WALL_STRIKE_WINDOW
    near = rows.iloc[max(atm_index - window, 0): atm_index + window + 1]

    total_ce_oi = rows["ce_oi"].fillna(0).sum()
    total_pe_oi = rows["pe_oi"].fillna(0).sum()
    pcr = total_pe_oi / total_ce_oi if total_ce_oi > 0 else None

    above = near[near["strike"] >= spot]
    below = near[near["strike"] <= spot]

    call_wall = (
        float(above.loc[above["ce_oi"].fillna(0).idxmax(), "strike"])
        if not above.empty and above["ce_oi"].fillna(0).max() > 0 else None
    )
    put_wall = (
        float(below.loc[below["pe_oi"].fillna(0).idxmax(), "strike"])
        if not below.empty and below["pe_oi"].fillna(0).max() > 0 else None
    )

    atm_row = rows.loc[atm_index]
    ivs = [v for v in [atm_row.get("ce_iv"), atm_row.get("pe_iv")] if pd.notna(v)]

    return {
        "source": chain.get("source"),
        "expiry": chain.get("expiry"),
        "spot": round(spot, 2),
        "atm_strike": atm_strike,
        "pcr": _num(pcr),
        "call_oi_wall": call_wall,   # heavy call writing above spot ~ resistance
        "put_oi_wall": put_wall,     # heavy put writing below spot ~ support
        "atm_iv": _num(sum(ivs) / len(ivs)) if ivs else None,
        "total_ce_oi": int(total_ce_oi),
        "total_pe_oi": int(total_pe_oi),
    }


def pick_contract(chain, side, spot):
    """
    Nearest-expiry contract for `side` ("CE" or "PE") whose |delta| is closest
    to TARGET_DELTA among strikes that actually trade. Falls back to ATM.
    """

    if not chain:
        return None

    rows = chain.get("rows")
    if rows is None or rows.empty:
        return None

    prefix = side.lower()
    candidates = rows[rows[f"{prefix}_ltp"].fillna(0) > 0].copy()

    traded = candidates[candidates[f"{prefix}_volume"].fillna(0) > 0]
    if not traded.empty:
        candidates = traded

    if candidates.empty:
        return None

    deltas = candidates[f"{prefix}_delta"].abs()

    if deltas.notna().any():
        choice = candidates.loc[(deltas - config.TARGET_DELTA).abs().idxmin()]
        method = f"|delta| closest to {config.TARGET_DELTA}"
    else:
        choice = candidates.loc[(candidates["strike"] - spot).abs().idxmin()]
        method = "at-the-money (no greeks available)"

    return {
        "side": side,
        "expiry": chain.get("expiry"),
        "strike": float(choice["strike"]),
        "trading_symbol": choice.get(f"{prefix}_symbol"),
        "ltp": _num(choice.get(f"{prefix}_ltp")),
        "delta": _num(choice.get(f"{prefix}_delta"), 3),
        "iv": _num(choice.get(f"{prefix}_iv")),
        "theta": _num(choice.get(f"{prefix}_theta")),
        "open_interest": _num(choice.get(f"{prefix}_oi"), 0),
        "volume": _num(choice.get(f"{prefix}_volume"), 0),
        "selection": method,
        "source": chain.get("source"),
    }


# ============================================================
# TIME OF DAY
# ============================================================

def _time_checks(now: datetime, expiry_text=None):
    blockers, warnings = [], []

    if now.weekday() >= 5:
        warnings.append("Market is closed (weekend); view is based on the last completed candles.")
        return blockers, warnings

    t = (now.hour, now.minute)
    open_t = _hhmm(config.MARKET_OPEN)
    close_t = _hhmm(config.MARKET_CLOSE)

    if close_t <= t < _hhmm(config.FNO_CLOSE):
        warnings.append(f"The index stopped at {config.MARKET_CLOSE}; options trade until {config.FNO_CLOSE}. "
                        "Manage open positions; no new trade now.")
    elif t < open_t or t >= close_t:
        warnings.append(
            "Market is closed; view is based on the last completed candles. "
            "Re-check after the open before acting."
        )
        return blockers, warnings

    if t < _hhmm(config.NO_TRADE_BEFORE):
        blockers.append(f"Before {config.NO_TRADE_BEFORE}: opening volatility, wait for the first candles to settle.")

    if t >= _hhmm(config.NO_NEW_TRADES_AFTER):
        blockers.append(f"After {config.NO_NEW_TRADES_AFTER}: too little session left for a new intraday option buy.")

    if expiry_text and str(expiry_text)[:10] == now.date().isoformat():
        warnings.append("Expiry day: option premiums decay very fast today.")

    return blockers, warnings


def _contract_with_levels(chain, side, spot, levels):
    """pick_contract() plus delta-based premium stop/target."""

    contract = pick_contract(chain, side, spot)

    if contract and levels and contract["delta"] is not None and contract["ltp"]:
        delta = abs(contract["delta"])
        risk = delta * config.STOP_ATR_MULT * levels["atr_15m"]
        reward = delta * levels.get("premium_target_mult", config.TARGET_ATR_MULT) * levels["atr_15m"]
        contract["approx_premium_stop"] = round(max(contract["ltp"] - risk, 0.05), 2)
        contract["approx_premium_target"] = round(contract["ltp"] + reward, 2)
        contract["premium_note"] = (
            "Delta-based estimate of where the premium would be when the underlying "
            "hits the stop/target; ignores gamma, theta and IV changes."
        )

    return contract


def contracts_for(chain, next_chain, side, spot, levels, now):
    """
    Suggested contract on the nearest expiry, plus the same trade on the next
    expiry when the nearest is within NEAR_EXPIRY_DAYS.
    Returns (contract, next_contract, expiry_alert, warnings).
    """

    warnings = []
    next_contract, expiry_alert = None, None
    contract = _contract_with_levels(chain, side, spot, levels)

    if contract is None and chain is None:
        warnings.append("No option chain, so no specific strike is suggested.")

    days = _days_to_expiry(contract, now)

    if contract and days is not None and days <= config.NEAR_EXPIRY_DAYS:
        when = "today" if days <= 0 else "tomorrow" if days == 1 else f"in {days} days"
        headline = "This is an EXPIRY-DAY trade" if days <= 0 else f"This option expires {when}"
        expiry_alert = {
            "days_to_expiry": days,
            "headline": headline,
            "detail": (
                "Very little time value left: the premium can fall sharply, even to zero by "
                "3:30 PM, if the move is slow or sideways, even when the direction is right. "
                "Cheap but high risk; size down and keep a tight stop."
            ),
        }

        next_contract = _contract_with_levels(next_chain, side, spot, levels)
        if next_contract:
            next_contract["why"] = (
                "More time for the move to play out and much slower time decay; "
                "costs more premium up front."
            )
        else:
            warnings.append("Next expiry's option chain was unavailable, so no later-expiry contract is shown.")

    return contract, next_contract, expiry_alert, warnings


def _days_to_expiry(contract, now):
    if not contract or not contract.get("expiry"):
        return None
    try:
        expiry = pd.Timestamp(str(contract["expiry"])[:10]).date()
    except ValueError:
        return None
    today = pd.Timestamp(now).date() if now is not None else datetime.now().date()
    return (expiry - today).days


# ============================================================
# MAIN
# ============================================================

def recommend(symbol, overall, chain=None, now=None, apply_time_filters=False, next_chain=None):
    """
    Returns:
        action        BUY_CALL | BUY_PUT | NO_TRADE
        direction     BULLISH | BEARISH | None
        confidence    HIGH | MEDIUM | LOW
        points        confidence points
        reasons       evidence supporting the direction
        blockers      why a trade is not suggested (empty when it is)
        warnings      caveats that do not block
        levels        underlying spot / stop / target (ATR based)
        contract      suggested option contract, nearest expiry (or None)
        next_contract same trade on the next expiry, only when the nearest
                      expiry is within NEAR_EXPIRY_DAYS (or None)
        expiry_alert  {"days_to_expiry", "headline", "detail"} when the
                      nearest expiry is that close (or None)
        chain_summary PCR, OI walls, ATM IV (or None)
    """

    timeframes = overall.get("timeframes", {})
    tf5 = timeframes.get("5m", {})
    tf15 = timeframes.get("15m", {})

    bias = overall.get("overall_bias", "NEUTRAL")
    confirmation = overall.get("higher_timeframe_confirmation", "")
    state = overall.get("market_state", "")
    agreement = overall.get("timeframe_agreement", "")
    structure = overall.get("structure_agreement", "")
    momentum = overall.get("momentum_agreement", "")
    strength = overall.get("overall_trend_strength", "")

    reasons, blockers, warnings = [], [], []
    points = 0

    # ---------- direction ----------
    if bias in BULLISH_BIASES:
        direction, side, word = "BULLISH", "CE", "BULLISH"
    elif bias in BEARISH_BIASES:
        direction, side, word = "BEARISH", "PE", "BEARISH"
    else:
        direction, side, word = None, None, None
        blockers.append(f"No directional edge: overall bias is {bias} (score {overall.get('weighted_score')}).")

    if direction:
        reasons.append(f"Overall multi-timeframe bias is {bias} (weighted score {overall.get('weighted_score')}).")

        # ---------- hard gates ----------
        if confirmation in (f"FULL_{word}_CONFIRMATION", f"PARTIAL_{word}_CONFIRMATION"):
            reasons.append(f"Higher-timeframe confirmation: {confirmation}.")
        else:
            blockers.append(f"Lower timeframes do not confirm the 1h direction ({confirmation}).")

        if agreement == "TIMEFRAME_CONFLICT":
            blockers.append("Bullish and bearish timeframes directly conflict.")

        if structure == "STRUCTURE_CONFLICT":
            blockers.append("Market structure conflicts across timeframes.")

        if strength == "WEAK":
            blockers.append("Trend strength is WEAK (low ADX); option buyers lose to time decay in ranges.")

        rsi5 = tf5.get("rsi")
        if isinstance(rsi5, (int, float)):
            if direction == "BULLISH" and rsi5 >= config.RSI_CHASE_LIMIT_LONG:
                blockers.append(f"5m RSI {rsi5:.1f} is stretched; wait for a pullback instead of chasing.")
            if direction == "BEARISH" and rsi5 <= config.RSI_CHASE_LIMIT_SHORT:
                blockers.append(f"5m RSI {rsi5:.1f} is stretched; wait for a bounce instead of chasing.")

        # ---------- confidence points ----------
        if state in (f"STRONG_{word}_ENVIRONMENT", f"{word}_WITH_CONFIRMATION"):
            points += 2
            reasons.append(f"Market state: {state}.")
        else:
            warnings.append(f"Market state is only {state}; not all of structure, momentum and confirmation agree.")

        if confirmation == f"FULL_{word}_CONFIRMATION":
            points += 1

        if momentum in (f"FULL_{word}_MOMENTUM", f"MOSTLY_{word}_MOMENTUM"):
            points += 1
            reasons.append(f"Momentum: {momentum}.")

        if structure in (f"FULL_{word}_STRUCTURE", f"MOSTLY_{word}_STRUCTURE"):
            points += 1
            reasons.append(f"Structure: {structure}.")

        if strength == "STRONG":
            points += 1
            reasons.append("Trend strength (weighted ADX) is STRONG.")

    # ---------- levels on the underlying ----------
    spot = None
    if chain and chain.get("underlying_ltp"):
        spot = float(chain["underlying_ltp"])
    elif isinstance(tf5.get("close"), (int, float)):
        spot = float(tf5["close"])

    atr15 = tf15.get("atr")
    levels = None

    if spot and isinstance(atr15, (int, float)) and atr15 > 0:
        sign = -1 if direction == "BEARISH" else 1
        levels = {
            "spot": round(spot, 2),
            "atr_15m": round(atr15, 2),
            "stop": round(spot - sign * config.STOP_ATR_MULT * atr15, 2),
            "target": round(spot + sign * config.TARGET_ATR_MULT * atr15, 2),
            "support_15m": tf15.get("support"),
            "resistance_15m": tf15.get("resistance"),
        }

        if direction == "BULLISH" and isinstance(tf15.get("resistance"), (int, float)):
            room = tf15["resistance"] - spot
            if 0 <= room < atr15:
                warnings.append(f"Only {room:.0f} points to 15m resistance ({tf15['resistance']}).")
        if direction == "BEARISH" and isinstance(tf15.get("support"), (int, float)):
            room = spot - tf15["support"]
            if 0 <= room < atr15:
                warnings.append(f"Only {room:.0f} points to 15m support ({tf15['support']}).")

    # ---------- option chain ----------
    chain_summary = summarise_chain(chain, spot)

    if chain_summary and direction:
        pcr = chain_summary["pcr"]
        if pcr is not None:
            if direction == "BULLISH":
                if pcr >= config.PCR_SUPPORTS_CALL:
                    points += 1
                    reasons.append(f"PCR {pcr} (put writing) supports the upside.")
                elif pcr <= config.PCR_SUPPORTS_PUT:
                    points -= 1
                    warnings.append(f"PCR {pcr} is low (call writing dominates), against a CALL.")
            else:
                if pcr <= config.PCR_SUPPORTS_PUT:
                    points += 1
                    reasons.append(f"PCR {pcr} (call writing) supports the downside.")
                elif pcr >= config.PCR_SUPPORTS_CALL:
                    points -= 1
                    warnings.append(f"PCR {pcr} is high (put writing dominates), against a PUT.")

        proximity = spot * config.OI_WALL_PROXIMITY_PCT / 100 if spot else 0

        if direction == "BULLISH" and chain_summary["call_oi_wall"]:
            gap = chain_summary["call_oi_wall"] - spot
            if 0 <= gap <= proximity:
                points -= 1
                warnings.append(f"Heavy call OI at {chain_summary['call_oi_wall']:.0f}, just above spot: likely resistance.")

        if direction == "BEARISH" and chain_summary["put_oi_wall"]:
            gap = spot - chain_summary["put_oi_wall"]
            if 0 <= gap <= proximity:
                points -= 1
                warnings.append(f"Heavy put OI at {chain_summary['put_oi_wall']:.0f}, just below spot: likely support.")

    # ---------- time of day ----------
    if apply_time_filters and now is not None:
        time_blockers, time_warnings = _time_checks(
            pd.Timestamp(now).to_pydatetime(),
            chain_summary["expiry"] if chain_summary else None,
        )
        blockers += time_blockers
        warnings += time_warnings
    elif not apply_time_filters:
        warnings.append("Time-of-day filters are off (synthetic data has no real session).")

    # ---------- final decision ----------
    if direction and not blockers and points < config.MIN_CONFIDENCE_POINTS:
        blockers.append(
            f"Evidence too thin: {points} confidence points, need {config.MIN_CONFIDENCE_POINTS}."
        )

    if direction and not blockers:
        action = "BUY_CALL" if direction == "BULLISH" else "BUY_PUT"
    else:
        action = "NO_TRADE"

    confidence = "HIGH" if points >= 5 else "MEDIUM" if points >= 3 else "LOW"

    contract, next_contract, expiry_alert = None, None, None

    if action != "NO_TRADE" and spot:
        contract, next_contract, expiry_alert, extra = contracts_for(chain, next_chain, side, spot, levels, now)
        warnings += extra

    if chain_summary and chain_summary.get("source") == "synthetic":
        warnings.append("Option chain is SYNTHETIC (dummy mode); strikes and premiums are not real.")

    return {
        "symbol": symbol,
        "action": action,
        "direction": direction,
        # A blocked trade has no confidence; `points` still shows setup quality.
        "confidence": confidence if action != "NO_TRADE" else "NONE",
        "points": points,
        "reasons": reasons,
        "blockers": blockers,
        "warnings": list(dict.fromkeys(warnings)),
        "levels": levels,
        "contract": contract,
        "next_contract": next_contract,
        "expiry_alert": expiry_alert,
        "chain_summary": chain_summary,
    }


# ============================================================
# CLI
# ============================================================

def format_recommendation(result) -> str:
    rec = result["recommendation"]
    lines = [
        "",
        "=" * 64,
        f"{result['symbol']}  [{result['data_mode']} data, as of {result['asof']:%Y-%m-%d %H:%M}]",
        "=" * 64,
        (
            f"ACTION: {rec['action'].replace('_', ' ')}   confidence: {rec['confidence']} ({rec['points']} pts)"
            if rec["action"] != "NO_TRADE"
            else f"ACTION: NO TRADE   (setup score {rec['points']} pts, but blocked or too weak)"
        ),
        f"Overall bias: {result['overall']['overall_bias']}   state: {result['overall']['market_state']}",
    ]

    def contract_lines(c, title):
        out = [
            f"{title}: {c['trading_symbol']}  strike {c['strike']:.0f} {c['side']}  exp {c['expiry']}  "
            f"LTP {c['ltp']}  delta {c['delta']}  IV {c['iv']}"
        ]
        if "approx_premium_stop" in c:
            out.append(f"  approx premium stop {c['approx_premium_stop']}  target {c['approx_premium_target']}")
        return out

    alert = rec.get("expiry_alert")

    if rec["contract"]:
        if alert:
            lines.append(f"!! {alert['headline']} - {alert['detail']}")
            lines += contract_lines(rec["contract"], "  Nearest expiry (high risk)")
        else:
            lines += contract_lines(rec["contract"], "Contract")

    if rec.get("next_contract"):
        lines.append(f">> Buy next expiry for better chances - {rec['next_contract']['why']}")
        lines += contract_lines(rec["next_contract"], "  Next expiry")

    if rec["levels"]:
        lv = rec["levels"]
        lines.append(f"Underlying: spot {lv['spot']}  stop {lv['stop']}  target {lv['target']}  (15m ATR {lv['atr_15m']})")

    for title, items in [("Why", rec["reasons"]), ("Blocked by", rec["blockers"]), ("Caution", rec["warnings"])]:
        if items:
            lines.append(f"{title}:")
            lines += [f"  - {item}" for item in items]

    return "\n".join(lines)


if __name__ == "__main__":
    from data_provider import get_provider
    from engine import run_live_analysis

    provider = get_provider()

    titles = {"scalp": "SCALP (1-10 min)", "swing30": "UP TO 30 MIN"}

    for symbol_key in config.SYMBOLS:
        result = run_live_analysis(provider, symbol_key)
        for key, rec in (result.get("styles") or {"main": result["recommendation"]}).items():
            view = dict(result, recommendation=rec, symbol=f"{symbol_key}  {titles.get(key, '')}")
            print(format_recommendation(view))
        ov = result["overall"]
        print(f"\nDay trend ({symbol_key}): {ov['overall_bias']}, {ov['overall_trend_strength']} strength, {ov['market_state']}")

    print("\nDecision support only, not financial advice. Backtest before trading.")
