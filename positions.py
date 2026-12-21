"""
Analysis of the user's open option positions on the index being viewed.

For each position:
  - strike, CE/PE, expiry (matched against the loaded option chains when
    possible), quantity, average price, live premium, P&L
  - an exit plan on the INDEX: the nearest level against the position is the
    stop ("exit if NIFTY breaks below 25,865, today's low"), the nearest level
    in its favour is the target; plus a premium stop
  - a verdict: HOLD (signals agree), WATCH (signals turning against it) or
    EXIT (a stop is hit, or a signal has flipped against the position)

Long (bought) options only get a full plan; sold options are shown with a
note, because their risk works the other way round.
"""

import re

import budget
import config
import profit_guard


def _parse(symbol, chains):
    """(strike, side, expiry, delta, ltp) from the chain rows, else from the symbol."""
    for chain in chains:
        if not chain:
            continue
        rows = chain.get("rows")
        if rows is None or rows.empty:
            continue
        for side in ("ce", "pe"):
            hit = rows[rows[f"{side}_symbol"] == symbol]
            if not hit.empty:
                r = hit.iloc[0]
                return (float(r["strike"]), side.upper(), chain.get("expiry"), r.get(f"{side}_delta"), r.get(f"{side}_ltp"),
                        r.get(f"{side}_theta"))

    m = re.search(r"(\d+)(CE|PE)$", symbol)
    if not m:
        return None, None, None, None, None, None
    digits, side = m.groups()
    # NIFTY / BANKNIFTY strikes are 5 digits at current levels; the digits
    # before them belong to the expiry code.
    strike = float(digits[-5:]) if len(digits) >= 5 else float(digits)
    return strike, side, None, None, None, None


def analyse_positions(raw, symbol, result, chains, quote_fn=None):
    if not raw:
        return []

    watch = result.get("levels_to_watch") or {}
    stats = result.get("day_stats") or {}
    spot = stats.get("last") or watch.get("price")
    styles = result.get("styles") or {}
    day_bias = str((result.get("overall") or {}).get("overall_bias", ""))

    out = []
    for pos in raw:
        sym = pos["trading_symbol"]
        qty = pos["quantity"]
        avg = pos["net_price"]
        strike, side, expiry, delta, chain_ltp, theta = _parse(sym, chains)

        ltp = None
        if quote_fn:
            try:
                ltp = quote_fn(sym)
            except Exception:
                ltp = None
        if ltp is None and isinstance(chain_ltp, (int, float)):
            ltp = float(chain_ltp)

        pnl = (ltp - avg) * qty if ltp is not None and avg else None
        pnl_pct = (ltp / avg - 1) * 100 * (1 if qty > 0 else -1) if ltp is not None and avg else None

        item = {
            "trading_symbol": sym, "strike": strike, "side": side, "expiry": expiry,
            "quantity": qty, "avg_price": avg, "ltp": ltp, "pnl": pnl, "pnl_pct": pnl_pct,
            "net_pnl": (round(pnl - budget.charges(avg * abs(qty), ltp * abs(qty)), 0)
                        if pnl is not None and qty > 0 else None),
            "realised_pnl": pos.get("realised_pnl"), "product": pos.get("product"),
            "verdict": "HOLD", "notes": [], "stop": None, "target": None, "premium_stop": None,
            "delta": delta if isinstance(delta, (int, float)) and delta == delta else None,
            "theta": theta if isinstance(theta, (int, float)) and theta == theta else None,
        }

        if qty < 0:
            item["verdict"] = "WATCH"
            item["notes"].append("This is a sold option; its risk runs the other way, so no exit plan is suggested here.")
            out.append(item)
            continue

        bullish = side == "CE"
        against = watch.get("below" if bullish else "above") or []
        favour = watch.get("above" if bullish else "below") or []
        if against:
            item["stop"] = profit_guard.ratchet_stop(
                sym, avg, {"level": against[0][1], "name": against[0][0]}, bullish
            )
        if favour:
            item["target"] = {"level": favour[0][1], "name": favour[0][0]}
        if avg:
            item["premium_stop"] = round(avg * (1 - config.POSITION_PREMIUM_STOP_PCT / 100), 2)

        reasons_exit, reasons_watch, reasons_hold = [], [], []

        # Stops
        if isinstance(spot, (int, float)) and item["stop"]:
            lvl = item["stop"]["level"]
            if (bullish and spot <= lvl) or (not bullish and spot >= lvl):
                reasons_exit.append(f"{symbol} is {'below' if bullish else 'above'} the stop level {lvl:,.2f}.")
        if ltp is not None and item["premium_stop"] and ltp <= item["premium_stop"]:
            reasons_exit.append(
                f"Premium {ltp:,.2f} is down more than {config.POSITION_PREMIUM_STOP_PCT}% from your {avg:,.2f}."
            )

        # Signals
        mine = "BUY_CALL" if bullish else "BUY_PUT"
        opposite = "BUY_PUT" if bullish else "BUY_CALL"
        names = {"scalp": "scalp", "swing30": "30-minute", "btst": "BTST"}
        for key, rec in styles.items():
            if key == "btst":  # an overnight read shouldn't drive an intraday exit
                continue
            action, lean = rec.get("action"), rec.get("direction")
            if action == opposite:
                reasons_exit.append(f"The {names.get(key, key)} signal now says {'buy put' if bullish else 'buy call'}.")
            elif action == mine:
                reasons_hold.append(f"The {names.get(key, key)} signal agrees ({'buy call' if bullish else 'buy put'}).")
            elif lean == ("BEARISH" if bullish else "BULLISH"):
                reasons_watch.append(f"The {names.get(key, key)} read is leaning {'put' if bullish else 'call'}.")

        if ("BEAR" in day_bias and bullish) or ("BULL" in day_bias and not bullish):
            reasons_watch.append(f"The day trend is {day_bias.replace('_', ' ').lower()}, against this position.")

        if isinstance(delta, (int, float)) and item["stop"] and ltp is not None and isinstance(spot, (int, float)):
            move = abs(spot - item["stop"]["level"])
            item["premium_at_stop"] = round(max(ltp - abs(delta) * move, 0.05), 2)

        if reasons_exit:
            item["verdict"], item["notes"] = "EXIT", reasons_exit + reasons_watch
        elif reasons_watch:
            item["verdict"], item["notes"] = "WATCH", reasons_watch + reasons_hold
        else:
            item["verdict"], item["notes"] = "HOLD", reasons_hold or ["Nothing against the position right now."]

        # Profit: trailing exit from the best premium, and pullback signs
        asof = result.get("asof")
        profit_guard.apply(item, result, spot, f"{asof:%H:%M}" if asof is not None else "",
                           lot=config.SYMBOLS.get(symbol, {}).get("lot_size", 1))

        if expiry and result.get("asof") is not None and str(expiry)[:10] == f"{result['asof']:%Y-%m-%d}":
            item["notes"].append("Expires today: premium decays fast into the close.")

        out.append(item)

    return out
