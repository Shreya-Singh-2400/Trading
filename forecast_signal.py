"""
Turns the model's forecast into a trade read (the "Forecast" tab), in the same
shape as the other reads so the contract, cost, Buy button, signal log and
alerts all work with it.

  - No model yet / still training           -> Sit out, says so
  - Model shows no proven edge on recent days -> Sit out, shows the lean only
  - Chance up >= the tested threshold         -> Buy call
  - Chance up <= 1 - threshold                -> Buy put
Stop-loss: the previous 5-min candle / nearest level (as elsewhere), else 1.2 x ATR.
Target: the model's median 30-minute move, at least 0.8 x ATR in the trade's direction.
The rule-based reads are shown as a cross-check, not a vote.
"""

import config
import lead_rules
from options_advisor import contracts_for, summarise_chain
from short_term import _session_gate


def _base(symbol, chain):
    return {
        "symbol": symbol, "mode": "forecast", "action": "NO_TRADE", "direction": None,
        "confidence": "NONE", "points": 0, "max_points": 5, "min_points": 1,
        "reasons": [], "blockers": [], "warnings": [], "levels": None,
        "contract": None, "next_contract": None, "expiry_alert": None,
        "chain_summary": summarise_chain(chain), "hold": None, "forecast": None,
    }


def recommend(symbol, fc, status, chain, next_chain, now, real_clock, ctx=None, rule_styles=None):
    rec = _base(symbol, chain)
    if not fc:
        state = (status or {}).get("state")
        rec["blockers"].append(
            "The forecast model is training on Groww history (first time takes a few minutes)."
            if state == "training" else
            f"No forecast model yet: {(status or {}).get('message') or 'it trains automatically on live data'}."
        )
        return rec

    rep = fc["report"]
    h = rep.get("trade_horizon") or "30"
    hz = rep["horizons"][h]
    p = fc[f"up_{h}"]
    rec["forecast"] = {"horizon": h, "p_up": p, **{k: fc[k] for k in ("up_15", "up_30", "q20", "q50", "q80", "drop_10", "rise_10")}}
    rec["hold"] = f"up to {h} minutes"
    up = p >= 0.5
    rec["direction"] = "BULLISH" if up else "BEARISH"
    side = "CE" if up else "PE"
    chance = p if up else 1 - p

    rec["reasons"].append(
        f"Model: {chance * 100:.0f}% chance {symbol} is {'higher' if up else 'lower'} in {h} minutes."
    )
    rec["reasons"].append(
        f"Likely 30-minute move: {fc['q20']:+.0f} to {fc['q80']:+.0f} points (middle {fc['q50']:+.0f})."
    )
    orng = fc.get("opening_range") or {}
    if orng:
        spot = fc["spot"]
        where = ("above the first 5-minute candle's high" if spot > orng["high"] else
                 "below the first 5-minute candle's low" if spot < orng["low"] else
                 "inside the first 5-minute candle's range")
        rec["reasons"].append(f"Price is {where} ({orng['low']:,.2f} to {orng['high']:,.2f}, middle {orng['mid']:,.2f}).")

    # Cross-check with the rule-based reads (information, not a vote)
    for key, name in (("swing30", "30-minute rules"), ("scalp", "scalp rules")):
        r = (rule_styles or {}).get(key) or {}
        if r.get("direction") and r["direction"] != rec["direction"]:
            rec["warnings"].append(f"The {name} lean the other way ({r['direction'].lower()}).")

    if not hz["has_edge"]:
        auc = rep[f"up_{h}"].get("auc")
        rec["blockers"].append(
            f"On the last {rep.get('test_days')} unseen days the model did not beat a coin flip reliably "
            f"(AUC {auc}), so it doesn't suggest trades right now."
        )
        return rec

    thr = hz["threshold"]
    if chance < thr:
        rec["blockers"].append(
            f"{chance * 100:.0f}% isn't confident enough: trades need {thr * 100:.0f}%+, the level at which "
            f"the model was right {hz['hit_when_confident'] * 100:.0f}% of the time on unseen days."
        )
        return rec

    # Levels
    spot = fc["spot"]
    atr = fc["atr"] or 1.0
    found = lead_rules.structure_stop(up, spot, (ctx or {}).get("prev5"), (ctx or {}).get("stop_levels"),
                                      atr, min_mult=0.5, max_mult=2.0)
    stop = found[0] if found else (spot - 1.2 * atr if up else spot + 1.2 * atr)
    move = max(fc["q50"] if up else -fc["q50"], 0.8 * atr)
    target = spot + move if up else spot - move
    risk = abs(spot - stop)
    rec["levels"] = {
        "spot": round(spot, 2), "stop": round(stop, 2), "target": round(target, 2),
        "atr_15m": round(risk, 2), "risk_label": "Risk (to stop-loss)",
        "premium_target_mult": move / risk if risk else 1.5,
    }
    if found:
        rec["reasons"].append(f"Stop-loss just beyond {found[1]} ({stop:,.2f}).")
    rec["warnings"].append(f"Exit at the stop-loss, the target, or after {h} minutes, whichever comes first.")

    gate_b, gate_w = _session_gate(now, config.SWING_START, config.SWING_STOP, "forecast trade", real_clock)
    rec["blockers"] += gate_b
    rec["warnings"] += gate_w
    if rec["blockers"]:
        return rec

    edge = chance - thr
    rec["points"] = min(5, 2 + int(edge / 0.03))
    rec["action"] = "BUY_CALL" if up else "BUY_PUT"
    rec["confidence"] = "HIGH" if edge >= 0.08 else "MEDIUM" if edge >= 0.03 else "LOW"
    chain_spot = float(chain["underlying_ltp"]) if chain and chain.get("underlying_ltp") else spot
    contract, next_contract, alert, extra = contracts_for(chain, next_chain, side, chain_spot, rec["levels"], now)
    rec.update(contract=contract, next_contract=next_contract, expiry_alert=alert)
    rec["warnings"] += extra
    return rec
