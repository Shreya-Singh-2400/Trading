"""
Change alerts for the auto-refreshing dashboard.

After each refresh the dashboard compares the new analysis with the previous
one for the same index and raises an alert when:
  - a trade signal changes (e.g. Sit out -> Buy put, Buy call -> Sit out)
  - price reaches the stop or target of the signal that was showing
  - the day trend flips between bullish and bearish
"""

STYLE_NAMES = {"scalp": "Scalp", "swing30": "30-min", "btst": "BTST"}
ACTION_WORDS = {"BUY_CALL": "Buy call", "BUY_PUT": "Buy put", "NO_TRADE": "Sit out"}


def _side(bias):
    bias = str(bias or "")
    return "bullish" if "BULL" in bias else "bearish" if "BEAR" in bias else "neutral"


def snapshot(result):
    """The few things alerts compare between refreshes."""
    styles = {}
    for key, rec in (result.get("styles") or {}).items():
        styles[key] = {"action": rec.get("action"), "levels": rec.get("levels")}
    positions = {
        p["trading_symbol"]: {"verdict": p.get("verdict"), "note": (p.get("notes") or [""])[0],
                              "label": f"{p['strike']:.0f} {p['side']}" if p.get("strike") else p["trading_symbol"]}
        for p in result.get("positions") or []
    }
    return {
        "positions": positions,
        "styles": styles,
        "day_side": _side(result.get("overall", {}).get("overall_bias")),
        "price": (result.get("day_stats") or {}).get("last"),
    }


def changes(symbol, before, after):
    """Alert messages (most urgent first) between two snapshots."""

    if not before:
        return []

    urgent, info = [], []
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
                urgent.append(f"{symbol} {name}: {ACTION_WORDS[old]} -> Sit out. If you're in the {held}, consider exiting.")
            else:
                urgent.append(f"{symbol} {name}: signal flipped to {ACTION_WORDS[new]}. Exit the {held}.")
        else:
            info.append(f"{symbol} {name}: new signal, {ACTION_WORDS[new]}.")

    for sym, now in (after.get("positions") or {}).items():
        was = (before.get("positions") or {}).get(sym)
        if not was or was["verdict"] == now["verdict"]:
            continue
        if now["verdict"] == "EXIT":
            urgent.insert(0, f"EXIT your {now['label']}: {now['note']}")
        elif now["verdict"] == "WATCH":
            info.append(f"Watch your {now['label']}: {now['note']}")
        elif now["verdict"] == "HOLD" and was["verdict"] != "HOLD":
            info.append(f"Your {now['label']} is back to hold.")

    if before.get("day_side") != after.get("day_side") and "neutral" not in (before.get("day_side"), after.get("day_side")):
        urgent.append(f"{symbol} day trend turned {after['day_side']} (was {before['day_side']}).")
    elif before.get("day_side") != after.get("day_side"):
        info.append(f"{symbol} day trend is now {after['day_side']} (was {before['day_side']}).")

    return urgent + info
