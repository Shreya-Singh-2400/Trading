"""
Change alerts for the auto-refreshing dashboard.

After each refresh the dashboard compares the new analysis with the previous
one for the same index and raises an alert when:
  - a trade signal changes (e.g. Sit out -> Buy put, Buy call -> Sit out)
  - price reaches the stop or target of the signal that was showing
  - the day trend flips between bullish and bearish
  - an open position's loss crosses LOSS_ALERT_RUPEES (Rs 1,000), and again at
    each further Rs 1,000 (2,000, 3,000, ...)
"""

import config

STYLE_NAMES = {"scalp": "Scalp", "swing30": "30-min", "btst": "BTST"}
ACTION_WORDS = {"BUY_CALL": "Buy call", "BUY_PUT": "Buy put", "NO_TRADE": "No new trade"}


def _side(bias):
    bias = str(bias or "")
    return "bullish" if "BULL" in bias else "bearish" if "BEAR" in bias else "neutral"


def stoploss_text(symbol, p):
    """'Stop-loss: exit if NIFTY goes below 25,610 (premium about ₹118); premium stop-loss ₹124' or ''."""
    parts = []
    s = p.get("stop")
    if s:
        word = "below" if p.get("side") == "CE" else "above"
        extra = f" (premium about ₹{p['premium_at_stop']:,.2f} there)" if p.get("premium_at_stop") else ""
        parts.append(f"exit if {symbol or 'the index'} goes {word} {s['level']:,.2f}, {s['name']}{extra}")
    trail = p.get("trail")
    if trail:
        parts.append(f"trailing exit at premium ₹{trail:,.2f}")
    elif p.get("premium_stop"):
        parts.append(f"premium stop-loss ₹{p['premium_stop']:,.2f}")
    return ("Stop-loss: " + "; ".join(parts) + ".") if parts else ""


def snapshot(result):
    """The few things alerts compare between refreshes."""
    styles = {}
    for key, rec in (result.get("styles") or {}).items():
        styles[key] = {"action": rec.get("action"), "levels": rec.get("levels")}
    positions = {
        p["trading_symbol"]: {"verdict": p.get("verdict"), "note": (p.get("notes") or [""])[0],
                              "label": f"{p['strike']:.0f} {p['side']}" if p.get("strike") else p["trading_symbol"],
                              "pnl": p.get("pnl"), "exit": p.get("exit_text"),
                              "stoploss": stoploss_text(result.get("symbol"), p)}
        for p in result.get("positions") or []
    }
    return {
        "positions": positions,
        "styles": styles,
        "day_side": _side(result.get("overall", {}).get("overall_bias")),
        "price": (result.get("day_stats") or {}).get("last"),
        "setups": {k: (v.get("side"), v.get("state"), v.get("at")) for k, v in (result.get("setups") or {}).items()
                   if v and (k != "second_dip" or v.get("state") == "triggered")},
    }


def changes(symbol, before, after, positions=True):
    """Alert messages (most urgent first) between two snapshots."""

    losses = loss_alerts(before, after)
    if not before:
        return losses

    urgent, info = losses, []
    price = after.get("price")

    for key, now in after["styles"].items():
        was = before["styles"].get(key)
        if not was:
            continue
        name = STYLE_NAMES.get(key, key)
        old, new = was["action"], now["action"]

        # Stop / target of the signal that was showing
        lv = was.get("levels") or {}
        if old in ("BUY_CALL", "BUY_PUT") and isinstance(price, (int, float)):
            stop, target = lv.get("stop"), lv.get("target")
            up = old == "BUY_CALL"
            if isinstance(stop, (int, float)) and ((up and price <= stop) or (not up and price >= stop)):
                urgent.append(f"{symbol} {name}: STOP hit at {price:,.2f} (stop {stop:,.2f}). Exit the {'call' if up else 'put'}.")
                continue
            if isinstance(target, (int, float)) and ((up and price >= target) or (not up and price <= target)):
                urgent.append(f"{symbol} {name}: TARGET reached at {price:,.2f}. Consider booking profit.")
                continue

        if old == new:
            continue

        if old in ("BUY_CALL", "BUY_PUT"):
            held = "call" if old == "BUY_CALL" else "put"
            if new == "NO_TRADE":
                urgent.append(f"{symbol} {name}: {ACTION_WORDS[old]} -> No new trade. If you're in the {held}, consider exiting.")
            else:
                urgent.append(f"{symbol} {name}: signal flipped to {ACTION_WORDS[new]}. Exit the {held}.")
        else:
            info.append(f"{symbol} {name}: new signal, {ACTION_WORDS[new]}.")

    names = {"second_dip": "second-dip entry", "marubozu_5m": "5-min marubozu", "marubozu_15m": "15-min marubozu"}
    for key, now in (after.get("setups") or {}).items():
        if (before.get("setups") or {}).get(key) != now:
            side = "buy (call)" if now[0] == "BULLISH" else "sell (put)"
            info.append(f"{symbol}: new {names.get(key, key)}, {side} side, at {now[2]}.")

    # positions=False: the 3-second loop alerts on the verdict the card actually shows (see app.py)
    for sym, now in ((after.get("positions") or {}).items() if positions else ()):
        was = (before.get("positions") or {}).get(sym)
        if not was or was["verdict"] == now["verdict"]:
            continue
        if now["verdict"] == "EXIT":
            urgent.insert(0, f"EXIT your {now['label']}: {now['note']} {now.get('exit') or ''} {now.get('stoploss') or ''}".strip())
        elif now["verdict"] == "BOOK_PROFIT":
            urgent.insert(0, f"BOOK PROFIT on your {now['label']}: {now.get('exit') or now['note']}")
        elif now["verdict"] == "TIGHTEN":
            info.append(f"Your {now['label']} is in profit with a pullback sign: {now['note']}")
        elif now["verdict"] == "WATCH":
            info.append(f"Caution on your {now['label']}: {now['note']}")
        elif now["verdict"] == "HOLD" and was["verdict"] != "HOLD":
            info.append(f"Your {now['label']} is back to hold.")

    if before.get("day_side") != after.get("day_side") and "neutral" not in (before.get("day_side"), after.get("day_side")):
        urgent.append(f"{symbol} day trend turned {after['day_side']} (was {before['day_side']}).")
    elif before.get("day_side") != after.get("day_side"):
        info.append(f"{symbol} day trend is now {after['day_side']} (was {before['day_side']}).")

    return urgent + info


def _loss_step(pnl):
    """0 below the threshold, 1 past Rs 1,000 loss, 2 past Rs 2,000, ..."""
    step = config.LOSS_ALERT_RUPEES
    if not isinstance(pnl, (int, float)) or step <= 0 or pnl > -step:
        return 0
    return int(-pnl // step)


def loss_alerts(before, after):
    out = []
    for sym, now in (after.get("positions") or {}).items():
        was = ((before or {}).get("positions") or {}).get(sym) or {}
        new_step = _loss_step(now.get("pnl"))
        if new_step > _loss_step(was.get("pnl")):
            out.append(
                f"LOSS ALERT: your {now['label']} is down ₹{-now['pnl']:,.0f} "
                f"(past ₹{new_step * config.LOSS_ALERT_RUPEES:,.0f}). "
                + (now.get("stoploss") or "Check your stop-loss.")
            )
    return out
