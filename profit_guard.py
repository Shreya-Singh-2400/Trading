"""
Protecting profit on bought options: when to book.

Nobody can say exactly when a move will turn. What can be done, and what this
does, is (1) never let a good profit turn into a small one, and (2) flag the
signs that usually come before a pullback, so you hear about them while you
are still in profit.

0. The index stop never loosens: as price moves your way the nearest level
   behind it rises (calls) / falls (puts), and the best one is kept even if
   price comes back, so the stop only ever trails in your favour.

1. Trailing exit on the premium. The highest premium since you bought is
   remembered (in .position_peaks.json). Once the position has been up 15% or
   more, an exit price is set that keeps part of the best profit:
       best gain 15-40%  -> keep 50% of it
       best gain 40-80%  -> keep 65%
       best gain 80%+    -> keep 75%
   If the premium falls to that price: BOOK PROFIT.

2. Pullback signs, checked while you are in profit (10%+):
   - the last 5-min candle closed beyond the previous one's low (calls) / high (puts)
   - premiums flipped: for a call, PUT rising and CALL falling (last 5 min)
   - the index is at the target level (yesterday's high, a resistance...)
   - the 5-min RSI is stretched (70+ for calls, 30- for puts)
   - the index crossed back through today's average price (VWAP)
   - for intraday (MIS), it's after 15:00
   One sign: TIGHTEN (shown, no alarm). Two or more: BOOK PROFIT (alarm).
   Reaching the target level also suggests booking at least half.
"""

import json
import time
from pathlib import Path

PEAKS = Path(__file__).resolve().parent / ".position_peaks.json"

TRAIL_START_PCT = 15
SIGNS_FROM_PCT = 10
KEEP = [(80, 0.75), (40, 0.65), (15, 0.50)]


def _load():
    try:
        return json.loads(PEAKS.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def _save(data):
    try:
        PEAKS.write_text(json.dumps(data))
    except OSError:
        pass


def update_peak(sym, avg, ltp, now_label):
    """Remember the highest premium for this position (keyed by symbol + buy price)."""
    data = _load()
    key = f"{sym}|{avg:.2f}"
    rec = data.get(key) or {"peak": 0, "at": ""}
    if ltp > rec.get("peak", 0):
        rec.update(peak=ltp, at=now_label)
    rec["seen"] = time.time()
    data[key] = rec
    # forget positions not seen for a week
    data = {k: v for k, v in data.items() if time.time() - v.get("seen", 0) < 7 * 86400}
    _save(data)
    return rec


def ratchet_stop(sym, avg, stop, bullish):
    """
    The index stop only ever moves in your favour: up for calls, down for puts.
    Returns the stop to use ({"level", "name"}), remembering the best one so far.
    """
    if not stop or not avg:
        return stop
    data = _load()
    key = f"{sym}|{avg:.2f}"
    rec = data.setdefault(key, {"peak": 0, "at": "", "seen": time.time()})
    best = rec.get("stop")
    better = best is None or (stop["level"] > best["level"] if bullish else stop["level"] < best["level"])
    if better:
        rec["stop"] = {"level": stop["level"], "name": stop["name"]}
        _save(data)
        return stop
    return {"level": best["level"], "name": f"{best['name']}, raised earlier" if bullish else f"{best['name']}, lowered earlier",
            "trailed": True}


def trail_price(avg, peak):
    best = (peak / avg - 1) * 100 if avg else 0
    for floor, keep in KEEP:
        if best >= floor:
            return round(avg + keep * (peak - avg), 2), keep, best
    return None, None, best


def pullback_signs(bullish, result, spot, product):
    signs = []
    c5 = result.get("last_5m_candles") or []
    if len(c5) >= 2:
        prev, last = c5[-2], c5[-1]
        if bullish and last["close"] < prev["low"]:
            signs.append(f"The last 5-min candle closed below the one before ({prev['low']:,.2f}).")
        if not bullish and last["close"] > prev["high"]:
            signs.append(f"The last 5-min candle closed above the one before ({prev['high']:,.2f}).")

    prem = result.get("premium") or {}
    if prem.get("state") == ("PUT_CONFIRMED" if bullish else "CALL_CONFIRMED"):
        signs.append(f"Premiums flipped: {'PUT up, CALL down' if bullish else 'CALL up, PUT down'} in the last 5 min.")

    watch = result.get("levels_to_watch") or {}
    ahead = (watch.get("above") if bullish else watch.get("below")) or []
    if ahead and isinstance(spot, (int, float)):
        name, lvl = ahead[0][0], ahead[0][1]
        if abs(lvl - spot) <= spot * 0.0012:
            signs.append(f"The index is at {name} ({lvl:,.2f}), where moves often stall or turn.")

    tf5 = (result.get("timeframes") or {}).get("5m") or {}
    rsi = tf5.get("rsi")
    if isinstance(rsi, (int, float)) and ((bullish and rsi >= 70) or (not bullish and rsi <= 30)):
        signs.append(f"5-min RSI is {rsi:.0f}: the move is stretched.")

    vwap = tf5.get("vwap")
    if isinstance(vwap, (int, float)) and isinstance(spot, (int, float)):
        if (bullish and spot < vwap) or (not bullish and spot > vwap):
            signs.append(f"The index is back {'below' if bullish else 'above'} today's average ({vwap:,.2f}).")

    asof = result.get("asof")
    if str(product or "").upper() == "MIS" and asof is not None and (asof.hour, asof.minute) >= (15, 0):
        signs.append("It's after 15:00 and this is intraday (MIS): book before the auto square-off.")
    return signs


def apply(item, result, spot, now_label):
    """Add peak, trailing exit and pullback signs to one bought position; may set BOOK_PROFIT / TIGHTEN."""
    ltp, avg = item.get("ltp"), item.get("avg_price")
    if not isinstance(ltp, (int, float)) or not avg or item["quantity"] <= 0:
        return
    bullish = item["side"] == "CE"
    peak = update_peak(item["trading_symbol"], avg, ltp, now_label)
    item["peak"], item["peak_at"] = peak["peak"], peak["at"]
    item["peak_pct"] = round((peak["peak"] / avg - 1) * 100, 1)

    trail, keep, best = trail_price(avg, peak["peak"])
    if trail:
        item["trail"] = trail
        item["trail_keep_pct"] = int(keep * 100)

    gain = (ltp / avg - 1) * 100
    if item["verdict"] == "EXIT":
        return   # a stop or a flipped signal already says exit

    book, notes = [], []
    if trail and ltp <= trail:
        book.append(f"Premium fell from its best ₹{peak['peak']:,.2f} to ₹{ltp:,.2f}, below your trailing exit "
                    f"₹{trail:,.2f}: book what's left of the profit.")

    if gain >= SIGNS_FROM_PCT:
        signs = pullback_signs(bullish, result, spot, item.get("product"))
        if len(signs) >= 2:
            book.append(f"Up {gain:.0f}% and {len(signs)} pullback signs:")
            book += signs
        elif signs:
            notes.append(f"Up {gain:.0f}%, one pullback sign; keep the trailing exit tight.")
            notes += signs
            if item["verdict"] == "HOLD":
                item["verdict"] = "TIGHTEN"

        tgt = item.get("target")
        if tgt and isinstance(spot, (int, float)):
            hit = spot >= tgt["level"] if bullish else spot <= tgt["level"]
            if hit:
                book.append(f"Target reached ({tgt['name']}, {tgt['level']:,.2f}): book at least half.")

    rest = [n for n in item["notes"] if not n.startswith("Nothing against")]
    if book:
        item["verdict"] = "BOOK_PROFIT"
        item["notes"] = book + rest
    elif notes:
        item["notes"] = notes + rest
