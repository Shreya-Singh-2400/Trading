"""
Stop-loss orders held at Groww for bought option positions.

Why: the dashboard only sees prices when it refreshes, and only while the laptop is on.
A stop-loss order sitting at the broker fires within milliseconds of the price touching it,
even if the dashboard, Wi-Fi or laptop is down.

  NRML  -> OCO smart order: stop-loss (SL-M) + target (LIMIT); whichever fills cancels the other.
  MIS   -> one SELL SL-M order (Groww's F&O OCO needs NRML).

What's placed is remembered in .protections.json so the dashboard can show it, move it up
(never down) as the trailing stop rises, and cancel it when the position is closed.
"""
import json
import math
import time
from pathlib import Path

PATH = Path(__file__).with_name(".protections.json")
TICK = 0.05
# Move the broker stop only when the new stop is at least this much higher (avoids order spam)
MIN_STEP_PCT = 1.0
MIN_STEP_RS = 0.50
# Keep the trigger at least this far under the live price, or the exchange fills it at once
GAP_PCT = 1.0

DONE = {"TRIGGERED", "COMPLETED", "EXECUTED", "CANCELLED", "EXPIRED", "FAILED", "REJECTED"}


def _load():
    try:
        return json.loads(PATH.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def _save(data):
    try:
        PATH.write_text(json.dumps(data, indent=1))
    except OSError:
        pass


def get(sym):
    return _load().get(sym)


def all_active():
    return _load()


def remember(sym, prot, trailing):
    data = _load()
    prot = dict(prot, trailing=bool(trailing), placed_at=time.time())
    data[sym] = prot
    _save(data)
    return prot


def forget(sym):
    data = _load()
    data.pop(sym, None)
    _save(data)


def set_trailing(sym, on):
    data = _load()
    if sym in data:
        data[sym]["trailing"] = bool(on)
        _save(data)


def _down(x):
    return round(math.floor(x / TICK + 1e-9) * TICK, 2)


def _up(x):
    return round(math.ceil(x / TICK - 1e-9) * TICK, 2)


def suggest(p):
    """
    Premium stop and target for one bought position:
      structure stop -> premium (via delta): beyond the last swing, at least one 5-min candle away
      30% max-loss stop: the outer limit
      trailing exit: once in profit
    The highest of these fires first, so it's the one used. If the structure stop is already
    passed, the fresh one (from the latest candles) is offered for anyone who keeps holding.
    Returns {"stop", "target", "why", "note"} or None.
    """
    ltp, avg = p.get("ltp"), p.get("avg_price")
    if not isinstance(ltp, (int, float)) or ltp <= 0 or (p.get("quantity") or 0) <= 0:
        return None
    options, note = [], None
    if p.get("premium_stop"):
        options.append((p["premium_stop"], "30% max-loss limit"))
    struct = p.get("premium_at_stop")
    if p.get("stop_hit") or (struct and struct >= ltp):
        struct = p.get("fresh_premium")
        note = "The chart stop is already hit; this is a fresh stop only if you choose to keep holding."
        name = (p.get("fresh_stop") or {}).get("name", "latest candles")
    else:
        name = (p.get("stop") or {}).get("name", "index stop")
    if struct and struct < ltp:
        options.append((struct, f"chart stop: index {name}"))
    if p.get("trail"):
        options.append((p["trail"], f"trailing exit (keeps {p.get('trail_keep_pct', '')}% of the best gain)"))
    # A stop so far below that the option would be almost worthless there (e.g. ₹0.05 on an
    # expiry-day option) protects nothing: leave it out and say so
    tiny = [(v, w) for v, w in options if v < 0.25 * ltp]
    options = [(v, w) for v, w in options if v >= 0.25 * ltp]
    if tiny:
        note = (note + " " if note else "") + ("The chart stop is so far away that the option would be almost "
                                               f"worthless there (≈ ₹{tiny[0][0]:,.2f}), so it isn't used.")
    # A stop the premium has already fallen through is no use as an order; say so and use what's left
    passed = [(v, w) for v, w in options if v >= ltp * (1 - GAP_PCT / 100)]
    options = [(v, w) for v, w in options if v < ltp * (1 - GAP_PCT / 100)]
    if passed:
        names = ", ".join(f"{w.split(' (')[0]} at ₹{v:,.2f}" for v, w in passed)
        note = (note + " " if note else "") + f"Already passed: {names}."
    if not options:
        return {"stop": None, "target": None, "why": "every stop is already passed", "note":
                (note or "") + " The plan says exit; there's no sensible stop-loss to place below the price."}
    stop, why = max(options)
    if why.startswith("30%") and stop >= ltp * 0.97:
        note = (note + " " if note else "") + "The 30% max-loss limit is almost reached."
    ceiling = ltp * (1 - GAP_PCT / 100)
    if stop >= ceiling:
        stop, why = ceiling, why + "; held 1% under the live price so it doesn't fill at once"
    stop = max(_down(stop), TICK)

    target = None
    delta, tgt = p.get("delta"), p.get("target")
    spot = p.get("spot")
    if isinstance(delta, (int, float)) and tgt and isinstance(spot, (int, float)):
        target = _up(ltp + abs(delta) * abs(tgt["level"] - spot))
        if target <= ltp * 1.02:
            target = None
    return {"stop": stop, "target": target, "why": why, "note": note}


def needs_move(prot, new_stop):
    """True when the trailing stop has risen enough to move the broker stop up."""
    if not prot or not prot.get("trailing") or not new_stop:
        return False
    old = prot.get("stop") or 0
    return new_stop - old >= max(MIN_STEP_RS, old * MIN_STEP_PCT / 100)


def reference(prefix="SL"):
    """8-20 alphanumeric characters, as Groww asks for smart orders."""
    return f"{prefix}{time.strftime('%y%m%d%H%M%S')}{int(time.time() * 1000) % 1000:03d}"
