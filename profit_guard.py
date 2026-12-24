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

3. How much to sell (whole lots; at least one lot is kept unless it's all):
   decided by the expected-value / Kelly model below whenever you're in
   profit. Floors that always apply: stop hit / signal against you -> all;
   intraday after 15:00 -> all; trailing exit hit -> at least 75% (all if the
   day trend isn't with you); target reached -> at least 50%. With 1 lot it's
   all or nothing.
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


SWING_BARS = 3        # the stop goes beyond the extreme of the last 3 closed 5-min candles
STOP_BUFFER_ATR = 0.25  # ...plus a quarter of a typical 5-min candle
MIN_STOP_ATR = 1.0      # ...and never closer than one typical 5-min candle to the price
MAX_STOP_ATR = 2.0      # ...nor further than two (caps the loss when the swing is far away)


def structure_stop(bullish, c5, spot, atr5):
    """
    Index stop for a bought option from price structure (the lead's rule: previous candles / a level):
      CALL: below the lowest low of the last 3 closed 5-min candles, minus a buffer
      PUT : above the highest high of the last 3, plus a buffer
    and at least one typical 5-min candle (ATR) away from the price, so normal wiggles don't hit it.
    Returns {"level", "name"} or None.
    """
    if not c5 or not isinstance(spot, (int, float)) or not atr5:
        return None
    bars = c5[-SWING_BARS:]
    if bullish:
        ext = min(b["low"] for b in bars)
        level = ext - STOP_BUFFER_ATR * atr5
        name = f"below the last {len(bars)} five-min candles' low {ext:,.2f}"
        if level > spot - MIN_STOP_ATR * atr5:
            level, name = spot - MIN_STOP_ATR * atr5, "one typical 5-min candle below the price (the swing low is too close)"
        if level < spot - MAX_STOP_ATR * atr5:
            level, name = spot - MAX_STOP_ATR * atr5, f"capped at 2 typical 5-min candles (the swing low {ext:,.2f} is too far)"
    else:
        ext = max(b["high"] for b in bars)
        level = ext + STOP_BUFFER_ATR * atr5
        name = f"above the last {len(bars)} five-min candles' high {ext:,.2f}"
        if level < spot + MIN_STOP_ATR * atr5:
            level, name = spot + MIN_STOP_ATR * atr5, "one typical 5-min candle above the price (the swing high is too close)"
        if level > spot + MAX_STOP_ATR * atr5:
            level, name = spot + MAX_STOP_ATR * atr5, f"capped at 2 typical 5-min candles (the swing high {ext:,.2f} is too far)"
    return {"level": round(level, 2), "name": name}


def premium_at(ltp, delta, spot, level, bullish):
    """Option premium when the index reaches `level` (delta estimate). Above ltp means the level is already passed."""
    if not all(isinstance(x, (int, float)) for x in (ltp, delta, spot, level)):
        return None
    room = (spot - level) if bullish else (level - spot)   # points left before the stop; negative = crossed
    return round(max(ltp - abs(delta) * room, 0.05), 2)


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
    best = rec.get("sstop")      # structure stop (v2); the old nearest-level "stop" is ignored
    better = best is None or (stop["level"] > best["level"] if bullish else stop["level"] < best["level"])
    if better:
        rec["sstop"] = {"level": stop["level"], "name": stop["name"]}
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

    fc = result.get("forecast") or {}
    if fc and (fc.get("report") or {}).get("pullback_edge"):
        p_pb = fc["drop_10"] if bullish else fc["rise_10"]
        if p_pb >= 0.6:
            signs.append(f"The model gives a {p_pb * 100:.0f}% chance of a pullback against you within 10 minutes.")

    asof = result.get("asof")
    if str(product or "").upper() == "MIS" and asof is not None and (asof.hour, asof.minute) >= (15, 0):
        signs.append("It's after 15:00 and this is intraday (MIS): book before the auto square-off.")
    return signs


# ============================================================
# 4. How much to keep: expected value + Kelly
# ============================================================
# For the next ~30 minutes, per unit of the option:
#   U = premium gained if the index reaches the next level in your favour
#       (target, capped at 3 x 5-min ATR) = distance x delta
#   D = premium lost if it falls back to your (trailing) stop or trailing exit,
#       whichever comes first, also capped at 3 x 5-min ATR = distance x delta
#   T = time decay over 30 minutes (theta)
#   p = estimated chance of reaching U before D: starts at the hit rate of past
#       30-minute signals in the signal log (50% until there are 30 of them),
#       then +5% for each read agreeing with you, -5% for each leaning against,
#       -7% for each pullback sign, +5% if the premiums confirm; kept in 15-85%.
#   Expected value of holding  EV = p*U - (1-p)*D - T
#   Kelly share                f  = EV / U   (the classic p - (1-p)/b, minus decay)
# Keep a share f / 0.40 of the lots (all of them at a strong edge of 0.40+),
# sell the rest. EV <= 0 means the odds no longer pay for the risk: sell all.

KELLY_FULL = 0.40
HORIZON_MIN = 30


def _base_p():
    try:
        import signal_log
        log = signal_log.summary()
        for row in (log or {}).get("stats", []):
            if row["style"] == "swing30" and row["closed"] >= 30 and row["win_rate_pct"] is not None:
                return row["win_rate_pct"] / 100, f"{row['win_rate_pct']}% hit rate of your last {row['closed']} 30-min signals"
    except Exception:
        pass
    return 0.5, "50% to start (the signal log will calibrate this after 30 signals)"


def hold_value(item, result, spot, signs, lot):
    tf5 = (result.get("timeframes") or {}).get("5m") or {}
    atr = tf5.get("atr")
    if not isinstance(spot, (int, float)) or not isinstance(atr, (int, float)) or atr <= 0:
        return None
    bullish = item["side"] == "CE"
    d = abs(item.get("delta") or 0.5)

    tgt = (item.get("target") or {}).get("level")
    up_pts = (tgt - spot if bullish else spot - tgt) if isinstance(tgt, (int, float)) else None
    if not up_pts or up_pts <= 0.2 * atr:
        up_pts = 1.5 * atr if not up_pts or up_pts <= 0 else up_pts
    up_pts = min(up_pts, 3 * atr)
    stop = (item.get("stop") or {}).get("level")
    dn_pts = (spot - stop if bullish else stop - spot) if isinstance(stop, (int, float)) else 1.5 * atr
    if item.get("trail") and item["ltp"] > item["trail"]:
        dn_pts = min(dn_pts, (item["ltp"] - item["trail"]) / d)   # the trailing exit gets you out first
    # Same 30-minute horizon both ways: a far stop won't be reached in 30 min either
    dn_pts = min(max(dn_pts, 0.5 * atr), 3 * atr)

    U = up_pts * d
    D = min(dn_pts * d, item["ltp"])
    theta = abs(item.get("theta") or 0)
    T = theta * HORIZON_MIN / 375          # theta is per trading day of 375 minutes

    fc = result.get("forecast") or {}
    rep = fc.get("report") or {}
    if fc and rep.get("has_edge"):
        # The trained model's own odds (tested on unseen days) replace the rule-of-thumb steps
        p = fc["up_30"] if bullish else 1 - fc["up_30"]
        p -= 0.04 * len(signs)
        p = min(max(p, 0.10), 0.90)
        ev = p * U - (1 - p) * D - T
        f = ev / U if U > 0 else -1
        return {
            "p": round(p, 2), "p_source": "the forecast model's 30-minute odds (tested on unseen days)",
            "up": round(U * lot, 0), "down": round(D * lot, 0), "decay": round(T * lot, 0),
            "ev": round(ev * lot, 0), "kelly": round(f, 2), "keep": min(max(f / KELLY_FULL, 0.0), 1.0),
        }

    p, p_src = _base_p()
    styles = result.get("styles") or {}
    mine, opp = ("BUY_CALL", "BUY_PUT") if bullish else ("BUY_PUT", "BUY_CALL")
    for key in ("scalp", "swing30"):
        rec = styles.get(key) or {}
        if rec.get("action") == mine:
            p += 0.05
        elif rec.get("action") == opp or rec.get("direction") == ("BEARISH" if bullish else "BULLISH"):
            p -= 0.05
    day = str((result.get("overall") or {}).get("overall_bias", ""))
    if ("BULL" in day) == bullish and ("BULL" in day or "BEAR" in day):
        p += 0.05
    elif "BULL" in day or "BEAR" in day:
        p -= 0.05
    if (result.get("premium") or {}).get("state") == ("CALL_CONFIRMED" if bullish else "PUT_CONFIRMED"):
        p += 0.05
    p -= 0.07 * len(signs)
    p = min(max(p, 0.15), 0.85)

    ev = p * U - (1 - p) * D - T
    f = ev / U if U > 0 else -1
    keep = min(max(f / KELLY_FULL, 0.0), 1.0)
    return {
        "p": round(p, 2), "p_source": p_src, "up": round(U * lot, 0), "down": round(D * lot, 0),
        "decay": round(T * lot, 0), "ev": round(ev * lot, 0), "kelly": round(f, 2), "keep": keep,
    }


EV_MARGIN = 40.0   # rupees per 75 qty: holding must be expected to lose at least this much to say "consider exit"


def exit_plan(item, lot, pct, why):
    """How many lots to sell: pct of the lots held, in whole lots, keeping at least one when pct < 100."""
    qty = int(item["quantity"])
    lot = int(lot or 1)
    lots = qty // lot if qty % lot == 0 else None
    if not lots:                      # odd quantity: work in units
        n = qty if pct >= 100 else max(1, int(qty * pct / 100 + 0.5))
        item.update(exit_qty=n, exit_lots=None, lots_held=None, exit_pct=pct,
                    exit_text=f"Sell {n} of {qty} ({why}).")
        return
    if pct >= 100 or lots == 1:
        n = lots
    else:
        n = min(max(1, int(lots * pct / 100 + 0.5)), lots - 1) if lots > 1 else 1
    keep = lots - n
    text = f"Sell {n} of {lots} lot{'s' if lots > 1 else ''} ({n * lot} qty)"
    if keep:
        text += f", keep {keep} with the trailing exit"
    if lots == 1 and pct < 100:
        text = ("Only 1 lot, so it can't be split: book it" if pct >= 50 else
                "Only 1 lot, so it can't be split: hold it with the trailing exit")
    item.update(exit_qty=n * lot, exit_lots=n, lots_held=lots, exit_pct=pct, exit_text=f"{text} ({why}).")


def apply(item, result, spot, now_label, lot=1):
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
    if item["verdict"] == "MOSTLY_LOST":
        return   # judgement call, explained on the card: no sell plan
    if item["verdict"] == "EXIT":
        exit_plan(item, lot, 100, "stop or signal against you: protect the capital")
        return   # a stop or a flipped signal already says exit

    day = str((result.get("overall") or {}).get("overall_bias", ""))
    trend_with_me = ("BULL" in day) if bullish else ("BEAR" in day)
    pct, why = 0, ""

    book, notes = [], []
    if trail and ltp <= trail and ltp <= avg:
        # The profit is gone: this is now an exit to stop a loss, not profit booking
        item["verdict"] = "EXIT"
        item["notes"] = [f"The profit is gone: the premium fell from its best ₹{peak['peak']:,.2f} back to "
                         f"₹{ltp:,.2f}, below your buy price ₹{avg:,.2f} (trailing exit was ₹{trail:,.2f}). "
                         "Exit so it doesn't turn into a bigger loss."] + [
            n for n in item["notes"] if not n.startswith("Nothing against")]
        exit_plan(item, lot, 100, "the profit has turned into a loss")
        return
    if trail and ltp <= trail:
        one_lot = item["quantity"] // max(int(lot), 1) <= 1
        pct, why = (75, "trailing exit hit; the day trend still favours you, so keep a small runner") \
            if trend_with_me and not one_lot else (100, "trailing exit hit")
        book.append(f"Premium fell from its best ₹{peak['peak']:,.2f} to ₹{ltp:,.2f}, below your trailing exit "
                    f"₹{trail:,.2f}: book what's left of the profit.")

    if gain >= SIGNS_FROM_PCT:
        signs = pullback_signs(bullish, result, spot, item.get("product"))
        late = any("after 15:00" in x for x in signs)
        if late:
            pct, why = 100, "intraday position near the close"
        if len(signs) >= 2:
            book.append(f"Up {gain:.0f}% and {len(signs)} pullback signs:")
            book += signs
            if len(signs) >= 3 and pct < 75:
                pct, why = 75, f"{len(signs)} pullback signs"
            elif pct < 50:
                pct, why = 50, "2 pullback signs"
        elif signs:
            notes.append(f"Up {gain:.0f}%, one pullback sign; keep the trailing exit tight.")
            notes += signs
            if item["verdict"] == "HOLD":
                item["verdict"] = "TIGHTEN"
            if pct < 25 and (item["quantity"] // max(int(lot), 1)) >= 4:
                pct, why = 25, "one pullback sign"

        tgt = item.get("target")
        if tgt and isinstance(spot, (int, float)):
            hit = spot >= tgt["level"] if bullish else spot <= tgt["level"]
            if hit:
                book.append(f"Target reached ({tgt['name']}, {tgt['level']:,.2f}): book at least half.")
                if pct < 50:
                    pct, why = 50, "target reached: lock half, trail the rest"

    # Losing positions: if holding is expected to lose more (often time decay near expiry), say so.
    # Exit charges are paid whenever you sell, now or later, so they don't change hold-vs-sell.
    # "In profit" means after charges: a gain smaller than the charges is still a small loss, so it is
    # judged like one (hold vs cut), not as profit booking. That stops Hold <-> Exit flipping at breakeven.
    net = item.get("net_pnl")
    in_profit = gain > 0 and (net is None or net > 0)
    if not in_profit:
        hv = hold_value(item, result, spot, [], lot)
        if hv:
            item["hold_value"] = hv
            days_left = None
            if item.get("expiry") and result.get("asof") is not None:
                import pandas as pd
                days_left = (pd.Timestamp(item["expiry"]).date() - pd.Timestamp(result["asof"]).date()).days
            backed = item.get("signal_backed") and not (days_left is not None and days_left <= 1)
            if backed and hv["ev"] < 0:
                # A fresh signal in this direction: the odds model alone doesn't overrule it; the stop does
                item["notes"] = [f"The {item['signal_backed']} signal still says {'buy call' if bullish else 'buy put'}: "
                                 "hold, and let the stop decide."] + [
                    n for n in item["notes"] if not n.startswith("Nothing against")]
            elif hv["ev"] < -EV_MARGIN * max(int(lot), 1) / 75:   # clearly negative, not a coin flip
                lots_held = max(item["quantity"] // max(int(lot), 1), 1)
                item["notes"] = [f"Holding is expected to lose about ₹{-hv['ev']:,.0f} more a lot in 30 minutes"
                                 + (" (mostly time decay: it expires " + ("tomorrow" if days_left == 1 else "today") + ")"
                                    if days_left is not None and days_left <= 1 else "")
                                 + ". Exiting now limits the loss."] + [
                    n for n in item["notes"] if not n.startswith("Nothing against")]
                if item["verdict"] in ("HOLD", "TIGHTEN"):
                    item["verdict"] = "EXIT" if days_left is not None and days_left <= 1 else "WATCH"
                exit_plan(item, lot, 100, "holding is expected to lose more than exiting now")
        return

    # Expected value of holding decides how much to keep, whenever you're in profit
    if in_profit:
        signs_now = pullback_signs(bullish, result, spot, item.get("product")) if gain >= SIGNS_FROM_PCT else []
        hv = hold_value(item, result, spot, signs_now, lot)
        if hv:
            item["hold_value"] = hv
            model_pct = int(round((1 - hv["keep"]) * 100))
            hard = pct if why.startswith(("intraday", "trailing", "target")) else 0
            backed = item.get("signal_backed")
            if backed and not hard and not book:
                # A fresh signal in this direction: don't book on the odds model alone; lock the gain instead
                model_pct = 0
                lock = item.get("avg_price")
                notes.insert(0, f"The {backed} signal still says {'buy call' if bullish else 'buy put'}, so hold; "
                                f"protect the gain by moving your stop-loss up to about ₹{lock:,.2f} (your buy price)."
                             if lock else f"The {backed} signal still agrees, so hold with the trailing exit.")
                if item["verdict"] == "HOLD":
                    item["verdict"] = "TIGHTEN"
            if model_pct >= hard:
                pct = model_pct
                why = ("the odds no longer pay for the risk: expected value of holding is below zero"
                       if hv["ev"] <= 0 else f"keeps the share the odds justify (Kelly {hv['kelly']:+.2f})")
            lots_held = item["quantity"] // max(int(lot), 1) or 1
            if 0 < pct < 100 and int(lots_held * pct / 100 + 0.5) == 0 and not why.startswith(("intraday", "trailing", "target")):
                pct = 0      # less than half a lot: not worth a sale
            if pct >= 50 and not book:
                worth = f"₹{hv['ev']:,.0f}" if hv["ev"] >= 0 else f"−₹{-hv['ev']:,.0f}"
                book.append(f"Holding is worth only about {worth} a lot now: book most of it.")
            elif 0 < pct < 50 and item["verdict"] == "HOLD":
                item["verdict"] = "TIGHTEN"
                notes.insert(0, "In profit; the odds favour taking some off.")
            elif pct == 0:
                notes.insert(0, f"Hold all: the odds still pay (about +₹{hv['ev']:,.0f} a lot expected over 30 min).")

    if pct:
        exit_plan(item, lot, pct, why)

    rest = [n for n in item["notes"] if not n.startswith("Nothing against")]
    if book:
        net = item.get("net_pnl")
        if net is not None and net <= 0:
            # The gross gain is smaller than the charges: this is cutting a small loss, not booking profit
            item["verdict"] = "EXIT"
            book.insert(0, f"Up ₹{item['pnl']:,.0f} before charges but about −₹{-net:,.0f} after them. Holding is "
                           "still expected to do worse, so exiting now loses the least.")
        else:
            item["verdict"] = "BOOK_PROFIT"
        item["notes"] = book + rest
    elif notes:
        item["notes"] = notes + rest
