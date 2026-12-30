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

import math
import re

import budget
import config
import profit_guard
import stop_review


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


_CACHE = __import__("pathlib").Path(__file__).resolve().parent / ".cache"
_BACKED = {"day": None, "map": {}}


def _now_hm():
    from data_provider import now_ist
    return now_ist().strftime("%H:%M")


def _backed(sym):
    """{signal key: first time it agreed} for one position, kept for the day (so a restart doesn't forget it)."""
    import json
    from data_provider import now_ist
    day = now_ist().strftime("%Y-%m-%d")
    if _BACKED["day"] != day:
        _BACKED.update(day=day, map={})
        try:
            _BACKED["map"] = json.loads((_CACHE / f"backed_{day}.json").read_text())
        except Exception:
            pass
    return _BACKED["map"].setdefault(sym, {})


def _save_backed():
    import json
    try:
        p = _CACHE / f"backed_{_BACKED['day']}.json"
        p.parent.mkdir(exist_ok=True)
        p.write_text(json.dumps(_BACKED["map"]))
    except Exception:
        pass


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
            "realised_pnl": pos.get("realised_pnl"), "product": pos.get("product"), "spot": spot,
            "verdict": "HOLD", "notes": [], "stop": None, "target": None, "premium_stop": None,
            "delta": delta if isinstance(delta, (int, float)) and delta == delta else None,
            "theta": theta if isinstance(theta, (int, float)) and theta == theta else None,
        }

        if item["delta"] is None and side in ("CE", "PE") and ltp and isinstance(spot, (int, float)) and strike:
            # Not in the option chain this page loaded (e.g. a later expiry than the nearest one): work the
            # delta out from its own price, so the index stop can be turned into a premium (and the SL button
            # offers the stop that comes first, not only the wide % stop)
            try:
                import instruments
                import my_positions
                from data_provider import now_ist
                exp = expiry or (instruments.describe(instruments.load(None), sym) or {}).get("expiry")
                if exp:
                    item["expiry"] = item["expiry"] or exp
                    d = my_positions.delta_of(ltp, spot, strike, exp, side, now_ist())
                    if isinstance(d, (int, float)) and d == d:
                        item["delta"] = d
                        delta = d
            except Exception:
                pass

        if qty < 0:
            item["verdict"] = "WATCH"
            item["notes"].append("This is a sold option; its risk runs the other way, so no exit plan is suggested here.")
            out.append(item)
            continue

        bullish = side == "CE"
        against = watch.get("below" if bullish else "above") or []
        favour = watch.get("above" if bullish else "below") or []
        atr5 = result.get("atr5")
        fresh = profit_guard.structure_stop(bullish, result.get("last_5m_candles"), spot, atr5)
        if fresh is None and against and isinstance(spot, (int, float)):
            fresh = {"level": against[0][1], "name": against[0][0]}   # no candle data: nearest level
        if fresh:
            item["stop"] = profit_guard.ratchet_stop(sym, avg, fresh, bullish)
            item["fresh_stop"] = fresh
        # Target: the first level in your favour that is at least half a 5-min candle away
        room = 0.5 * (result.get("atr5") or 0)
        for name_, lvl_ in favour:
            if isinstance(spot, (int, float)) and ((lvl_ - spot) if bullish else (spot - lvl_)) >= room:
                item["target"] = {"level": lvl_, "name": name_}
                break
        if avg:
            # Scaled to how far the option is from its strike (25 / 40 / 50%), see stop_review.py
            item["premium_stop_pct"], item["premium_stop_why"] = stop_review.stop_for(delta)
            item["premium_stop"] = round(avg * (1 - item["premium_stop_pct"] / 100), 2)

        reasons_exit, reasons_watch, reasons_hold = [], [], []

        # Stops
        if isinstance(spot, (int, float)) and item["stop"]:
            lvl = item["stop"]["level"]
            if (bullish and spot <= lvl) or (not bullish and spot >= lvl):
                item["stop_hit"] = True
                reasons_exit.append(f"Stop hit: {symbol} {spot:,.2f} is {'below' if bullish else 'above'} the stop {lvl:,.2f}.")
        if ltp is not None and item["premium_stop"] and ltp <= item["premium_stop"]:
            reasons_exit.append(
                f"Premium {ltp:,.2f} is down more than {item['premium_stop_pct']}% from your {avg:,.2f} (premium stop)."
            )

        # Signals
        mine = "BUY_CALL" if bullish else "BUY_PUT"
        opposite = "BUY_PUT" if bullish else "BUY_CALL"
        names = {"scalp": "scalp", "swing30": "30-minute", "btst": "BTST", "forecast": "forecast"}
        leans = []          # reads only leaning against (no signal): a caution, unless another read agrees
        for key, rec in styles.items():
            if key == "btst":  # an overnight read shouldn't drive an intraday exit
                continue
            action, lean = rec.get("action"), rec.get("direction")
            backed = _backed(f"{sym}@{avg}")
            if action == mine:
                backed.setdefault(key, _now_hm())
                lv = rec.get("levels") or {}
                if isinstance(lv.get("target"), (int, float)):
                    backed[f"{key}|target"] = float(lv["target"])
                if isinstance(lv.get("stop"), (int, float)):
                    # the signal's own stop (its latest while it still agrees): the trade's stop if you bought on it
                    backed[f"{key}|stop"] = float(lv["stop"])
                _save_backed()
            elif key in backed and key != "forecast" and action != opposite and not item.get("signal_stop_hit"):
                # The signal that backed this trade has gone (No new trade): say so on the card, the same as the bell
                gone = names.get(key, key)
                item["signal_gone"] = {"name": gone, "since": backed[key], "at": _now_hm()}
                reasons_watch.insert(0, f"The {gone} signal that backed this trade has turned to No new trade: "
                                        f"consider exiting, or tighten the stop.")
            if action == opposite:
                reasons_exit.append(f"The {names.get(key, key)} signal now says {'buy put' if bullish else 'buy call'}.")
            elif action == mine:
                reasons_hold.append(f"The {names.get(key, key)} signal agrees ({'buy call' if bullish else 'buy put'}).")
                item.setdefault("signal_backed", names.get(key, key))
            elif lean == ("BEARISH" if bullish else "BULLISH") and key != "forecast":
                # the forecast's lean only counts once it gives a real signal: without a proven edge it's a coin flip
                leans.append(f"The {names.get(key, key)} read is leaning {'put' if bullish else 'call'}.")
        # The stop of the signal you bought on: if it's tighter than the card's chart stop it becomes the stop
        # (so the card, the SL button and the bell all use the same one), and if it's been crossed: exit
        sig = [(names.get(k.split("|")[0], k.split("|")[0]), v) for k, v in _backed(f"{sym}@{avg}").items()
               if k.endswith("|stop") and isinstance(v, (int, float)) and not k.startswith("forecast")]
        if sig and isinstance(spot, (int, float)):
            nm, lvl = (max(sig, key=lambda x: x[1]) if bullish else min(sig, key=lambda x: x[1]))   # tightest
            cur = (item.get("stop") or {}).get("level")
            if cur is None or (bullish and lvl > cur) or (not bullish and lvl < cur):
                item["stop"] = {"level": lvl, "name": f"{nm} signal's stop"}
            item["signal_stop"] = {"name": nm, "level": lvl}
            if (bullish and spot <= lvl) or (not bullish and spot >= lvl):
                item["stop_hit"] = item["signal_stop_hit"] = True
                item.pop("signal_gone", None)
                reasons_watch[:] = [r for r in reasons_watch if "backed this trade" not in r]
                reasons_exit.insert(0, f"The {nm} signal you bought on hit its stop: {symbol} {spot:,.2f} is "
                                       f"{'below' if bullish else 'above'} {lvl:,.2f}. Exit.")
        tg = [(names.get(k.split("|")[0], k.split("|")[0]), v) for k, v in _backed(f"{sym}@{avg}").items()
              if k.endswith("|target") and isinstance(v, (int, float)) and not k.startswith("forecast")]
        if tg:
            # the nearest target of the signal(s) you bought on: reached -> book (see _signal_target)
            nm_t, lvl_t = (min(tg, key=lambda x: x[1]) if bullish else max(tg, key=lambda x: x[1]))
            item["signal_target"] = {"name": nm_t, "level": lvl_t}
        if leans and reasons_hold:
            # a read giving a buy in your direction outweighs another one only leaning against: hold, note the lean
            reasons_hold += [f"{n[:-1]}, but that's only a lean." for n in leans]
        else:
            reasons_watch += leans

        if ("BEAR" in day_bias and bullish) or ("BULL" in day_bias and not bullish):
            reasons_watch.append(f"The day trend is {day_bias.replace('_', ' ').lower()}, against this position.")

        if isinstance(delta, (int, float)) and item["stop"] and ltp is not None and isinstance(spot, (int, float)):
            item["premium_at_stop"] = profit_guard.premium_at(ltp, delta, spot, item["stop"]["level"], bullish)
            if item.get("target"):
                item["premium_at_target"] = profit_guard.premium_at(ltp, delta, spot, item["target"]["level"], bullish)
            if item.get("stop_hit") and item.get("fresh_stop"):
                # Stop already passed: this is where a new stop would go if you choose to keep holding
                item["fresh_premium"] = profit_guard.premium_at(ltp, delta, spot, item["fresh_stop"]["level"], bullish)
            at = item.get("fresh_premium") if item.get("stop_hit") else item["premium_at_stop"]
            if at and avg:
                # The 30% max-loss stop is higher (closer) when the chart stop is far: it fires first and caps the loss
                cap = item.get("premium_stop")
                if cap and cap > at and cap < ltp:   # a 30% stop already passed can't cap anything any more
                    at, item["loss_capped"] = cap, True
                item["loss_at_stop"] = round((at - avg) * qty - budget.charges(avg * qty, at * qty), 0)

        if reasons_exit:
            item["verdict"], item["notes"] = "EXIT", reasons_exit + reasons_watch
        elif reasons_watch:
            item["verdict"], item["notes"] = "WATCH", reasons_watch + reasons_hold
        else:
            item["verdict"], item["notes"] = "HOLD", reasons_hold or ["Nothing against the position right now."]

        # Mostly lost (premium down 85%+): a stop no longer protects much. What's left is small, so
        # exit vs hold is a judgement call, not a rule: show both sides instead of "Exit".
        if ltp is not None and avg and ltp <= MOSTLY_LOST * avg:
            left = ltp * qty
            exit_cost = config.BROKERAGE_PER_ORDER * 1.18 + 0.0019 * left
            item["verdict"] = "MOSTLY_LOST"
            item["mostly_lost"] = {"left": round(left), "net": round(left - exit_cost)}
            item["notes"] = [
                f"Down {abs(pnl_pct or 0):.0f}%: about ₹{left:,.0f} is left (≈ ₹{max(left - exit_cost, 0):,.0f} after exit charges).",
                "Exit: you get that back for sure. Hold: the most you can still lose is that amount, for a small "
                "chance the index moves far enough your way before expiry. It is your choice; the rules can't add much here.",
            ] + [n for n in reasons_exit + reasons_watch if n]
        # The signals' verdict before the profit check: the 3-second loop re-runs that check from here
        item["_base"] = {"verdict": item["verdict"], "notes": list(item["notes"])}
        # Profit: trailing exit from the best premium, and pullback signs
        asof = result.get("asof")
        profit_guard.apply(item, result, spot, f"{asof:%H:%M}" if asof is not None else "",
                           lot=config.SYMBOLS.get(symbol, {}).get("lot_size", 1))
        _signal_target(item, spot, symbol)

        if expiry and result.get("asof") is not None and str(expiry)[:10] == f"{result['asof']:%Y-%m-%d}":
            item["notes"].append("Expires today: premium decays fast into the close.")

        out.append(item)

    return out


def _signal_target(item, spot, symbol):
    """The signal you bought on reached its target and you're in profit: Book profit (the same as the bell)."""
    t = item.get("signal_target")
    if not t or item.get("verdict") == "EXIT" or not isinstance(spot, (int, float)):
        return
    bullish = item.get("side") == "CE"
    if not ((bullish and spot >= t["level"]) or (not bullish and spot <= t["level"])):
        return
    if not (isinstance(item.get("ltp"), (int, float)) and item.get("avg_price") and item["ltp"] > item["avg_price"]):
        return
    why = f"the {t['name']} signal you bought on reached its target"
    item["verdict"] = "BOOK_PROFIT"
    item["notes"] = [f"The {t['name']} signal you bought on reached its target: {symbol} {spot:,.2f} is "
                     f"{'above' if bullish else 'below'} {t['level']:,.2f}. Book the profit."] + \
                    [n for n in item.get("notes") or [] if not n.startswith("Hold all")]
    profit_guard.exit_plan(item, config.SYMBOLS.get(symbol, {}).get("lot_size", 1), 100, why)


MOSTLY_LOST = 0.15   # premium at or below 15% of the buy price
_SHOWN = {}          # trading symbol -> {"snap": the verdict shown, "cand": a new one, "n": checks in a row}
_EXIT_KEYS = ("exit_qty", "exit_lots", "lots_held", "exit_pct", "exit_text", "hold_value")
CONFIRM_CHECKS = 3   # a new Hold / Book profit / Tighten verdict must hold for 3 checks (~9 s) before it shows


def _recheck(p, result, spot, symbol, now_label):
    """Re-run the profit check (book / tighten / hold, odds of holding) at the live price."""
    base = p.get("_base")
    if not base or not result:
        return p
    q = dict(p)
    for k in _EXIT_KEYS:
        q.pop(k, None)
    q["verdict"], q["notes"] = base["verdict"], list(base["notes"])
    profit_guard.apply(q, result, spot, now_label, lot=config.SYMBOLS.get(symbol, {}).get("lot_size", 1))
    _signal_target(q, spot, symbol)
    snap = lambda x: {k: x.get(k) for k in ("verdict", "notes") + _EXIT_KEYS}
    st = _SHOWN.get(p["trading_symbol"])
    if st is None:
        st = _SHOWN[p["trading_symbol"]] = {"snap": snap(p), "cand": None, "n": 0}
    new = q["verdict"]
    if new == st["snap"]["verdict"]:
        st["snap"], st["cand"], st["n"] = snap(q), None, 0
        return q                       # same verdict, fresh numbers and reasons
    st["n"] = st["n"] + 1 if st["cand"] == new else 1
    st["cand"] = new
    if new == "EXIT" or st["n"] >= CONFIRM_CHECKS:
        st["snap"], st["cand"], st["n"] = snap(q), None, 0
        return q
    # Not confirmed yet: fresh prices, but keep showing the last verdict so a close call doesn't flicker
    held = dict(q)
    for k, v in st["snap"].items():
        if v is None:
            held.pop(k, None)
        else:
            held[k] = v
    return held


def refresh_live(item, ltp, spot, symbol, now_label="", result=None):
    """
    Fast-loop update of one analysed position with a fresh premium (and index) price:
    P&L, best price, trailing exit, premium at the index stop, and exit checks.
    With `result` (the latest full analysis) it also re-runs the profit check at the live price, so
    Hold / Book profit / Tighten follow the price within seconds (a change must last ~9 s to show).
    A hit stop or trailing exit always shows at once.
    Returns a short alert text when a stop or the trailing exit is hit, else None.
    """
    p = dict(item)
    if not isinstance(ltp, (int, float)) or ltp <= 0:
        return p, None
    qty, avg = p.get("quantity") or 0, p.get("avg_price")
    p["ltp"] = ltp
    if isinstance(spot, (int, float)):
        p["spot"] = spot
    p["live"] = True
    if (p.get("quantity") or 0) > 0:
        stop_review.track(p["trading_symbol"], avg, ltp, p.get("delta"))
    if avg:
        p["pnl"] = (ltp - avg) * qty
        p["pnl_pct"] = (ltp / avg - 1) * 100 * (1 if qty > 0 else -1)
        if qty > 0:
            p["net_pnl"] = round(p["pnl"] - budget.charges(avg * qty, ltp * qty), 0)
    if qty <= 0 or not avg:
        return p, None

    bullish = p.get("side") == "CE"
    peak = profit_guard.update_peak(p["trading_symbol"], avg, ltp, now_label)
    p["peak"], p["peak_at"] = peak["peak"], peak.get("at") or p.get("peak_at")
    p["peak_pct"] = round((peak["peak"] / avg - 1) * 100, 1)
    trail, keep, _ = profit_guard.trail_price(avg, peak["peak"])
    if trail:
        p["trail"], p["trail_keep_pct"] = trail, int(keep * 100)

    stop = p.get("stop")
    if stop and isinstance(p.get("delta"), (int, float)) and isinstance(spot, (int, float)):
        p["premium_at_stop"] = profit_guard.premium_at(ltp, p["delta"], spot, stop["level"], bullish)
    if p.get("target") and isinstance(p.get("delta"), (int, float)) and isinstance(spot, (int, float)):
        p["premium_at_target"] = profit_guard.premium_at(ltp, p["delta"], spot, p["target"]["level"], bullish)

    name = f"{p['strike']:.0f} {p['side']}" if p.get("strike") else p["trading_symbol"]
    hit = None
    if stop and isinstance(spot, (int, float)) and ((bullish and spot <= stop["level"]) or (not bullish and spot >= stop["level"])):
        hit = f"STOP: {symbol} {spot:,.2f} crossed the stop {stop['level']:,.2f}. Exit {name} (₹{ltp:,.2f})."
        p["stop_hit"] = True
    elif p.get("premium_stop") and ltp <= p["premium_stop"]:
        hit = f"STOP: {name} premium ₹{ltp:,.2f} is at/below the premium stop ₹{p['premium_stop']:,.2f}."
    elif trail and ltp <= trail:
        hit = (f"EXIT: {name} fell from its best ₹{peak['peak']:,.2f} to ₹{ltp:,.2f}, "
               f"below the trailing exit ₹{trail:,.2f}" + (" — the profit is gone." if ltp <= avg else ": book it."))
    if not hit and result is not None:
        p = _recheck(p, result, spot if isinstance(spot, (int, float)) else p.get("spot"), symbol, now_label)
    if hit and p.get("verdict") == "MOSTLY_LOST":
        hit = None                     # a stop on what's left isn't worth an alarm; the card explains both sides
    if hit:
        if p.get("verdict") != "EXIT":
            p["verdict"] = "EXIT"
            p["notes"] = [hit.split(": ", 1)[1]] + list(p.get("notes") or [])
            lot = config.SYMBOLS.get(symbol, {}).get("lot_size", 1)
            profit_guard.exit_plan(p, lot, 100, "live check: stop or trailing exit hit")
    return p, hit


# ============================================================
# Adding to a winner ("pyramiding"): only in profit, only when the trend is confirmed again
# ============================================================

ADD_MIN_GAIN_PCT = 4.0     # the position must already be up this much
ADD_LAST_TIME = (14, 30)   # no adding after 14:30
ADD_MAX_LOTS = 4           # never more than 4 lots in one contract


def add_lot_suggestion(p, result, lot, balance, now_hm):
    """
    {"lots": 1, "cost", "new_avg", "stop", "why"} when adding one lot makes sense, else None.
    Rules: already in profit (4%+); the position's own verdict is Hold / Tighten (never when it says
    book, exit or caution); a fresh buy in the same direction from the Scalp or Up to 30 min read;
    before 14:30; under 4 lots; the lot fits the balance. The stop then moves to the new average,
    so the whole position can't end in a loss.
    """
    qty, avg, ltp = p.get("quantity") or 0, p.get("avg_price"), p.get("ltp")
    if qty <= 0 or not avg or not isinstance(ltp, (int, float)) or ltp <= avg:
        return None
    if p.get("verdict") not in ("HOLD", "TIGHTEN") or (p.get("exit_pct") or 0) > 0:
        return None
    if (ltp / avg - 1) * 100 < ADD_MIN_GAIN_PCT or tuple(now_hm) >= ADD_LAST_TIME:
        return None
    lot = int(lot or 1)
    if qty // lot >= ADD_MAX_LOTS:
        return None
    want = "BUY_CALL" if p.get("side") == "CE" else "BUY_PUT"
    names = {"scalp": "Scalp", "swing30": "Up to 30 min"}
    agree = [names[k] for k in ("swing30", "scalp") if ((result.get("styles") or {}).get(k) or {}).get("action") == want]
    if not agree:
        return None
    cost = ltp * lot
    if not isinstance(balance, (int, float)) or balance < cost:
        return None
    new_avg = (avg * qty + ltp * lot) / (qty + lot)
    stop = math.floor(new_avg * 20) / 20         # down to the 0.05 tick
    if stop >= ltp * 0.98:          # too close to the price to hold as a stop
        return None
    return {"lots": 1, "qty": lot, "cost": round(cost, 2), "new_avg": round(new_avg, 2), "stop": round(stop, 2),
            "why": f"up {(ltp / avg - 1) * 100:.1f}% and {' and '.join(agree)} {'both say' if len(agree) > 1 else 'says'} "
                   f"buy {'call' if want == 'BUY_CALL' else 'put'} again"}


def back_with_setups(items, setups):
    """
    A lead's setup (second dip, marubozu) firing in a bought position's direction counts for it:
    it's added as a reason to hold, and a 'Caution' that comes only from short reads leaning the
    other way becomes 'Hold' while the setup is fresh (a stop hit still says exit).
    """
    setups = setups or {}
    for it in items or []:
        if (it.get("quantity") or 0) <= 0 or it.get("side") not in ("CE", "PE"):
            continue
        side = "BULLISH" if it["side"] == "CE" else "BEARISH"
        backing = []
        sd = setups.get("second_dip")
        if sd and sd.get("state") == "triggered" and sd.get("side") == side:
            t = str(sd.get("at") or "")
            till = ""
            try:
                h, m = (int(x) for x in t[:5].split(":"))
                till = f", counts till {(h * 60 + m + 15) // 60:02d}:{(h * 60 + m + 15) % 60:02d}"
            except ValueError:
                pass
            backing.append(f"Second-dip entry at {t} is in your favour{till}.")
        for key, tf in (("marubozu_5m", "5-min"), ("marubozu_15m", "15-min")):
            mz = setups.get(key)
            if mz and mz.get("side") == side and (mz.get("ago") or 0) <= 1:
                backing.append(f"{tf} marubozu ({mz.get('at')}) is in your favour.")
        if not backing:
            continue
        base = it.setdefault("_base", {"verdict": it.get("verdict"), "notes": list(it.get("notes") or [])})
        if base.get("verdict") == "WATCH" and not it.get("stop_hit"):
            base["verdict"] = "HOLD"
        base["notes"] = backing + [n for n in base.get("notes") or [] if not n.startswith("Nothing against")]
        if it.get("verdict") == "WATCH" and not it.get("stop_hit") and not (it.get("exit_pct") or 0):
            it["verdict"] = "HOLD"
        it["notes"] = backing + [n for n in it.get("notes") or [] if not n.startswith("Nothing against")]
