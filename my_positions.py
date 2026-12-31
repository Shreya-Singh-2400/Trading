"""
Your own positions on the Stocks and Commodities tabs: stocks bought or sold today, stock futures /
options (e.g. BIOCON 410 PE), and MCX futures / options. Live P&L, a stop and two targets, and a
Hold / Exit verdict.

Levels are on the underlying (the stock's price, or the MCX futures price), the same way the
suggested trades are drawn:
  - entry: your price for a stock or future; for an option, the underlying's price when the
    dashboard first saw the position (kept for the day in .cache)
  - stop: today's low (bought) / high (sold), but at least half a normal day's range (or 0.6%)
    away from the entry, and at most 3% (stocks) / 1.5% (MCX)
  - Target 1 = 1x the risk, Target 2 = 1.5x; once Target 1 is reached the stop moves to the entry
Verdicts (first that applies): intraday close near -> Exit; stop crossed -> Exit; Target 2 ->
Book profit; Target 1 reached -> Tighten; chart turned against -> Consider exit; else Hold.
"""

import json
import math
import time
from pathlib import Path

import decay
import instruments
import markets
import stop_review

CACHE = Path(".cache")
INDICES = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX"}
_MEM = {}


def premium_at(prem_now, u_now, u_level, strike, expiry, typ, now, r=0.065):
    """The option's premium if the underlying moves from u_now to u_level today: Black-Scholes with the
    volatility implied by the premium now (time to expiry unchanged). None if it can't be worked out."""
    import math
    from datetime import datetime
    try:
        exp = datetime.strptime(str(expiry)[:10], "%Y-%m-%d").replace(hour=15, minute=30)
        t = max((exp - now.replace(tzinfo=None)).total_seconds(), 3600) / (365 * 24 * 3600)
    except ValueError:
        return None
    ncdf = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))

    def price(sp, sig):
        d1 = (math.log(sp / strike) + (r + sig * sig / 2) * t) / (sig * math.sqrt(t))
        d2 = d1 - sig * math.sqrt(t)
        if typ == "CE":
            return sp * ncdf(d1) - strike * math.exp(-r * t) * ncdf(d2)
        return strike * math.exp(-r * t) * ncdf(-d2) - sp * ncdf(-d1)

    lo, hi = 0.01, 5.0
    if not (price(u_now, lo) <= prem_now <= price(u_now, hi)):
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        if price(u_now, mid) < prem_now:
            lo = mid
        else:
            hi = mid
    v = price(u_level, (lo + hi) / 2)
    return round(max(v, 0.05) * 20) / 20     # whole 5-paise ticks


BE_CHARGES = {"opt": 0.02, "other": 0.002}   # (older % pad; the trigger now uses the rupee charges below)
ORDER_FEE = 20 * 1.18      # Groww brokerage per executed F&O order, with 18% GST
TAX_RATE = 0.0015          # STT on the sell + exchange, SEBI and stamp charges, roughly, of the turnover


def charges(avg, qty, sell=None):
    """Rupees of charges for buying qty at avg and selling at sell (≈ avg): two orders plus taxes."""
    sell = sell or avg
    return 2 * ORDER_FEE + TAX_RATE * (avg + sell) * abs(qty)


def _tick_up(v):
    return math.ceil(round(v * 20, 6)) / 20


def _tick_down(v):
    return math.floor(round(v * 20, 6)) / 20


def breakeven_trigger(it, p_now, groww_stop=None):
    """For a bought position in profit: the stop trigger that makes it a no-loss trade after charges, while
    the price is still at least one tick above it (Groww refuses a sell stop at or above the price). None
    when that's no longer possible, or your Groww stop-loss is already at or above your price."""
    q, avg = it.get("quantity") or 0, it.get("avg") or 0
    if q <= 0 or not avg or not p_now:
        return None
    if groww_stop and (groww_stop.get("stop") or 0) >= avg:
        return None
    # the real charges spread over the quantity: on a ₹450 position they're ~10%, on ₹25,000 well under 1%
    trig = _tick_up(avg + charges(avg, q) / q)
    trig = max(trig, avg + 0.05)
    return round(trig, 2) if p_now >= trig + 0.10 else None


def delta_of(prem_now, u_now, strike, expiry, typ, now, r=0.065):
    """The option's delta at today's implied volatility (None if it can't be worked out)."""
    import math
    lo_p, hi_p = premium_at(prem_now, u_now, u_now * 0.999, strike, expiry, typ, now), \
        premium_at(prem_now, u_now, u_now * 1.001, strike, expiry, typ, now)
    if lo_p is None or hi_p is None:
        return None
    return (hi_p - lo_p) / (u_now * 0.002)


def _refs(today):
    path = CACHE / f"mypos_ref_{today}.json"
    try:
        return path, json.loads(path.read_text())
    except (OSError, ValueError):
        return path, {}


def _read(provider, kind):
    """Raw positions for this tab, cached 3 s (the tab refreshes every 5 s)."""
    hit = _MEM.get(kind)
    if hit and time.time() - hit[0] < 1.5:
        return hit[1]
    rows, err = [], None
    segs = ("CASH", "FNO") if kind == "stocks" else ("COMMODITY",)
    good = _MEM.setdefault(f"good_{kind}", {})
    for seg in segs:
        try:
            # The provider object can outlive a code update (Streamlit keeps it until a full restart),
            # so call the method from the current code rather than from the object
            import data_provider
            fn = getattr(provider, "segment_positions", None) or (
                lambda sg: data_provider.GrowwDataProvider.segment_positions(provider, sg))
            got = [dict(r, segment=seg) for r in fn(seg)]
            good[seg] = got
        except Exception as exc:
            # A failed read (often Groww's rate limit) keeps the last good list, so cards don't vanish and return
            got = good.get(seg, [])
            if seg not in good:
                err = f"Couldn't read your {seg.lower()} positions from Groww: {str(exc)[:120]}"
        rows += got
    _MEM[kind] = (time.time(), (rows, err))
    return rows, err


def read(provider, kind, now):
    """{'positions': [...], 'error': str|None} for kind 'stocks' or 'commodities'."""
    rows, err = _read(provider, kind)
    if not rows:
        return {"positions": [], "error": err}
    df = instruments.load(provider)
    today = now.strftime("%Y-%m-%d")
    items = []
    for r in rows:
        sym = r["trading_symbol"]
        if r["segment"] == "CASH":
            d = {"underlying": sym, "type": "EQ"}
        else:
            d = instruments.describe(df, sym) or {}
            if not d.get("underlying"):
                continue
        if kind == "stocks" and (d["underlying"] in INDICES or any(sym.upper().startswith(i) and sym[len(i):len(i) + 1].isdigit()
                                                                    for i in INDICES)):
            continue          # index contracts live on the Index F&O tab
        typ = d.get("type") or "EQ"
        bought = r["quantity"] > 0
        side = (1 if bought else -1) * (-1 if typ == "PE" else 1)    # which way the underlying should move
        items.append(dict(r, **d, side=side))
    if not items:
        return {"positions": [], "error": err}

    # Live prices: the contracts themselves, and each underlying's price and day range
    seg_ex = {}
    for it in items:
        seg_ex.setdefault((it["segment"], it.get("exchange") or ("MCX" if it["segment"] == "COMMODITY" else "NSE")), []).append(it["trading_symbol"])
    last_px = _MEM.setdefault("px", {})
    ltp = {}
    for (seg, ex), syms in seg_ex.items():
        try:
            ltp.update(provider.ltps(seg, ex, syms))
        except Exception:
            pass
    for k_ in [it["trading_symbol"] for it in items]:
        if ltp.get(k_):
            last_px[k_] = ltp[k_]
        elif last_px.get(k_):
            ltp[k_] = last_px[k_]
    und_sym = {}
    if kind == "stocks":
        for it in items:
            und_sym[it["underlying"]] = it["underlying"]
        useg, uex = "CASH", "NSE"
    else:
        for it in items:
            fut, _ = instruments.mcx_contracts(df, it["underlying"], now.date()) if df is not None else (None, None)
            und_sym[it["underlying"]] = (fut or {}).get("trading_symbol") if fut is not None else None
            if it["type"] == "FUT":
                und_sym[it["underlying"]] = it["trading_symbol"]
        useg, uex = "COMMODITY", "MCX"
    usyms = [s for s in set(und_sym.values()) if s]
    try:
        bars = provider.ohlc(useg, uex, usyms) if usyms else {}
    except Exception:
        bars = {}
    try:
        ulast = provider.ltps(useg, uex, usyms) if usyms else {}
    except Exception:
        ulast = {}
    for k_ in usyms:
        if ulast.get(k_):
            last_px["u_" + k_] = ulast[k_]
        elif last_px.get("u_" + k_):
            ulast[k_] = last_px["u_" + k_]
    last_bar = _MEM.setdefault("bars", {})
    for k_ in usyms:
        if bars.get(k_):
            last_bar[k_] = bars[k_]
        elif last_bar.get(k_):
            bars[k_] = last_bar[k_]
    atrs = {}
    if kind == "stocks":
        try:
            atrs = markets._prev_closes(provider, usyms, today)
        except Exception:
            atrs = {}

    # Stop-losses you placed in the Groww app (SL / SL-M / GTT / OCO on F&O contracts)
    ext = {}
    if any(it["segment"] == "FNO" for it in items):
        try:
            import data_provider
            fn = getattr(provider, "external_stops", None) or (
                lambda: data_provider.GrowwDataProvider.external_stops(provider))
            ext = fn() or {}
        except Exception:
            ext = {}
    path, refs = _refs(today)
    changed = False
    out = []
    for it in items:
        sym, us = it["trading_symbol"], und_sym.get(it["underlying"])
        p_now = ltp.get(sym)
        u = ulast.get(us) if us else None
        b = bars.get(us) or {}
        bought = it["quantity"] > 0          # this position's own (the earlier loop's value was the last item's)
        if it["type"] in ("EQ", "FUT") and p_now:
            u = u or p_now
        pos = {**it, "ltp": p_now, "u": u, "u_sym": us, "groww_stop": ext.get(sym),
               "groww_stop_known": it["segment"] == "FNO"}
        if p_now and it["avg"]:
            pos["pnl"] = (p_now - it["avg"]) * it["quantity"]
            pos["pnl_pct"] = (p_now / it["avg"] - 1) * 100 * (1 if it["quantity"] > 0 else -1)
            pos["be_trig"] = breakeven_trigger(it, p_now, ext.get(sym))
        if not u:
            pos.update(verdict="HOLD", why="No live price for the underlying yet.")
            out.append(pos)
            continue
        key = f"{sym}|{it['avg']:.2f}"        # not the quantity: booking half keeps the same entry, peak and trail
        ref = refs.get(key)
        if not ref:
            entry = it["avg"] if it["type"] in ("EQ", "FUT") else u
            ref = refs[key] = {"entry": entry, "peak": u, "qty0": it["quantity"]}
            changed = True
        entry, side = ref["entry"], it["side"]
        if side * (u - ref["peak"]) > 0:
            ref["peak"] = u
            changed = True
        hi, lo = max(b.get("high") or u, u), min(b.get("low") or u, u)
        if kind == "stocks":
            atr = (atrs.get(it["underlying"]) or {}).get("atr") or 0
            room = max(markets.MIN_STOP_ATR * atr, markets.MIN_STOP_PCT / 100 * entry)
            widest = markets.MAX_RISK_PCT / 100 * entry
        else:
            room = markets.MIN_COMMODITY_RISK / 100 * entry
            widest = markets.MAX_COMMODITY_RISK / 100 * entry
        if side > 0:
            stop = max(min(lo, entry - room), entry - widest)
        else:
            stop = min(max(hi, entry + room), entry + widest)
        lv = markets.levels(entry, stop, side)
        t1_hit = side * (ref["peak"] - lv["t1"]) >= 0
        # A normal swing for it now: the stop room, or a third of today's range if that's wider. Stops that
        # lock a gain sit at least this far back, so an ordinary dip doesn't knock you out before the move
        swing = max(room, 0.35 * ((max(b.get("high") or u, u)) - min(b.get("low") or u, u)))
        trail = None
        if t1_hit:
            # after Target 1: the stop trails the best price by a normal swing, never below your entry
            trail = max(entry, ref["peak"] - swing) if side > 0 else min(entry, ref["peak"] + swing)
            stop = trail
        lot = int(float(it.get("lot") or 0))
        lots = (int(abs(it["quantity"]) // lot) or 1) if lot else None
        qty0 = abs(ref.get("qty0") or it["quantity"])
        half_done = abs(it["quantity"]) < qty0
        o = b.get("open")
        rng = hi - lo
        where = (u - lo) / rng if rng > 0 else 0.5
        from_open = (u / o - 1) * 100 if o else 0
        th = 0.3 if kind == "stocks" else 0.2
        chart = 1 if (from_open >= th and where >= 0.7) else -1 if (from_open <= -th and where <= 0.3) else 0
        intraday = str(it.get("product") or "").upper() in ("MIS", "INTRADAY")
        late = (now.hour, now.minute) >= ((15, 15) if kind == "stocks" else (23, 0))
        name = it["underlying"]
        if intraday and late:
            v, why = "EXIT", "Intraday position: square off now, before the broker does it for you."
        elif side * (u - stop) <= 0:
            v, why = "EXIT", (f"{name} {'fell to' if side > 0 else 'rose to'} the stop ({stop:,.2f})"
                              + (", back to your entry after Target 1." if t1_hit else "."))
        elif side * (u - lv["target"]) >= 0:
            v, why = "BOOK_PROFIT", f"{name} reached Target 2 ({lv['target']:,.2f}): exit the rest."
        elif t1_hit and not half_done and (lots is None or lots >= 2):
            part = f"{lots // 2} of {lots} lots" if lots else "half your quantity"
            v, why = "BOOK_PROFIT", (f"Target 1 ({lv['t1']:,.2f}) reached: book half ({part}) and trail the rest: exit it if "
                                     f"{name} {'falls back to' if side > 0 else 'rises back to'} {trail:,.2f}.")
        elif t1_hit:
            v, why = "TIGHTEN", ((f"Half booked; trailing the rest" if half_done else f"Target 1 ({lv['t1']:,.2f}) reached; trailing it")
                                 + f": exit if {name} {'falls back to' if side > 0 else 'rises back to'} {trail:,.2f} "
                                 f"(it moves up with the best price, a normal swing behind).")
        elif chart == -side:
            v, why = "CONSIDER_EXIT", (f"The chart turned against you: {name} is {from_open:+.1f}% from today's open, near the "
                                       f"day's {'low' if side > 0 else 'high'}.")
        else:
            v, why = "HOLD", (f"{name} needs to {'rise' if side > 0 else 'fall'} to {lv['t1']:,.2f} for Target 1; "
                              f"exit if it {'falls below' if side > 0 else 'rises above'} {stop:,.2f}.")
        prem = {}
        if it["type"] in ("CE", "PE") and p_now and it.get("strike") and it.get("expiry"):
            for nm, lvl in (("stop", stop), ("t1", lv["t1"]), ("target", lv["target"]), ("entry", entry)):
                prem[nm] = premium_at(p_now, u, lvl, float(it["strike"]), it["expiry"], it["type"], now)
        # "Lock it at no loss" only where a normal dip can't reach it: the stop sits a swing below the price (in the
        # option, the premium if the underlying slipped back one swing), and only once that's above your price +
        # charges. Before then the card says how far it still has to go.
        if pos.get("be_trig") or (p_now and it["avg"] and bought and side * (u - entry) > 0):
            q_ = abs(it["quantity"])
            be = max(_tick_up(it["avg"] + charges(it["avg"], q_) / q_), it["avg"] + 0.05) if q_ else None  # no-loss level
            if it["type"] in ("CE", "PE") and it.get("strike") and it.get("expiry"):
                back = premium_at(p_now, u, u - side * swing, float(it["strike"]), it["expiry"], it["type"], now)
            else:
                back = u - swing if it["quantity"] > 0 else None
            if be and back:
                if back >= be and back < p_now - 0.05:
                    pos["be_trig"] = _tick_down(back)
                    pos["be_note"] = f"{name} can dip a normal swing ({swing:,.2f}) before it's hit"
                else:
                    pos["be_trig"] = None
                    pos["be_wait"] = {"at": _tick_up(be + (p_now - back)), "be": be}
        # Premium stop, scaled to how far the option is from its strike (25 / 40 / 50%): whichever comes first
        pstop = pstop_pct = dlt = None
        pstop_why = ""
        if it["type"] in ("CE", "PE") and p_now and it["avg"] and bought:
            dlt = delta_of(p_now, u, float(it.get("strike") or 0), it.get("expiry"), it["type"], now) if it.get("strike") else None
            pstop_pct, pstop_why = stop_review.stop_for(dlt)
            pstop = round(it["avg"] * (1 - pstop_pct / 100) * 20) / 20
            # Near expiry (2 sessions or fewer): lock in gains, since the premium melts fast. Up 15% at best:
            # the stop moves to your price; up 30%: half the best gain is kept
            try:
                from datetime import date as _date
                near = decay.sessions_left(now.date(), _date.fromisoformat(str(it.get("expiry"))[:10])) <= 2
            except ValueError:
                near = False
            if near:
                ref["peak_p"] = max(ref.get("peak_p", 0), p_now)
                changed = True
                best = ref["peak_p"] / it["avg"] - 1
                lock = (it["avg"] + 0.5 * (ref["peak_p"] - it["avg"])) if best >= 0.30 else it["avg"] if best >= 0.15 else None
                if lock:
                    lock = round(lock * 20) / 20
                    if lock > pstop:
                        pstop, pstop_why = lock, (f"profit lock: it was up {best:.0%} at best"
                                                  + (", half of that kept" if best >= 0.30 else ", stop at your price"))
                        pstop_pct = round((1 - pstop / it["avg"]) * 100)
            stop_review.track(sym, it["avg"], p_now, dlt)
            if p_now <= pstop and v != "EXIT":
                v, why = "EXIT", (f"The premium (₹{p_now:,.2f}) fell to the premium stop ₹{pstop:,.2f} ({pstop_why}): exit.")
            elif "profit lock" in pstop_why and v == "HOLD":
                v, why = "TIGHTEN", (f"Lock the gain ({pstop_why.replace('profit lock: ', '')}). Set your stop-loss in Groww at ₹{pstop:,.2f} "
                                     f"and exit if the call falls back to it.").replace("call", "put" if it["type"] == "PE" else "call")
        # Time decay near expiry: what holding to the next session costs if the price stays put
        dnote, o = "", None
        if it["type"] in ("CE", "PE") and p_now and it.get("strike") and it.get("expiry") and bought:
            o = decay.overnight(p_now, u, float(it["strike"]), it["expiry"], it["type"], now,
                                close_hm=(15, 45) if kind == "stocks" else (23, 30))
            dnote = decay.warning(o, "call" if it["type"] == "CE" else "put")
        # Stock options on their expiry day: Groww closes open ones after 1:00 PM, so the cut-off is 12:45
        # (not 15:15), and "held overnight" doesn't apply
        exp_today = False
        if kind == "stocks" and it["type"] in ("CE", "PE") and it.get("expiry"):
            exp_today = str(it["expiry"])[:10] == now.strftime("%Y-%m-%d")
        if exp_today:
            dnote = "Expires today: Groww squares off open stock options after 1:00 PM, often at a poor price."
            if v != "EXIT" and (now.hour, now.minute) >= (12, 30):
                v, why = "EXIT", "Expiry today: exit now, before Groww closes it after 1:00 PM."
        cut = (15, 0) if kind == "stocks" else (23, 0)
        if dnote and not exp_today and v in ("HOLD", "TIGHTEN", "CONSIDER_EXIT") and (now.hour, now.minute) >= cut \
                and o and o["loss_pct"] >= 25:
            v, why = "EXIT", (f"Exit by {'15:15' if kind == 'stocks' else '23:15'}: don't carry it. " + dnote)
        if v == "HOLD" and prem.get("t1") is not None and prem.get("stop") is not None:
            kind_ = "call" if it["type"] == "CE" else "put"
            why = (f"Book half when the {kind_} reaches about ₹{prem['t1']:,.2f} ({name} {'above' if side > 0 else 'below'} "
                   f"{lv['t1']:,.2f}); exit if {name} goes {'below' if side > 0 else 'above'} {stop:,.2f} "
                   f"(premium about ₹{prem['stop']:,.2f})"
                   + (f" or the {kind_} falls to ₹{pstop:,.2f} ({pstop_pct}% below your price), whichever comes first."
                      if pstop else "."))
        # Stock options: Groww closes open ones after 1:00 PM on expiry day (they can need delivery of shares)
        exp_rule = ""
        if kind == "stocks" and it["type"] in ("CE", "PE") and it.get("expiry"):
            try:
                from datetime import date as _date
                e = _date.fromisoformat(str(it["expiry"])[:10])
                if decay.sessions_left(now.date(), e) <= 2:
                    exp_rule = (f"Groww closes open stock options after 1:00 PM on expiry day ({e:%a %d %b}) and may "
                                "block new buys near the strike before then.")
            except ValueError:
                pass
        # A strike past Target 2 is "out of reach" only when it would gain little even if the trade works:
        # under +30% at Target 2 (estimated), or close to expiry. A month-out option can still gain plenty.
        reach = ""
        if it["type"] in ("CE", "PE") and it.get("strike") and bought:
            k = float(it["strike"])
            past = (it["type"] == "CE" and k > lv["target"]) or (it["type"] == "PE" and k < lv["target"])
            gain_t2 = (prem["target"] / it["avg"] - 1) * 100 if prem.get("target") and it["avg"] else None
            try:
                from datetime import date as _date
                close = decay.sessions_left(now.date(), _date.fromisoformat(str(it.get("expiry"))[:10])) <= 5
            except ValueError:
                close = False
            if past and (close or (gain_t2 is not None and gain_t2 < 30)):
                reach = (f"The strike ({k:g}) is past Target 2 ({lv['target']:,.2f})"
                         + (f": even there this {'call' if it['type'] == 'CE' else 'put'} would be up only about "
                            f"{gain_t2:.0f}%" if gain_t2 is not None else "")
                         + (" and expiry is close" if close else "") + ". A strike near the price follows the move.")
        # The verdict stays Hold / Book profit / Exit like the index cards; a near-expiry option gets a
        # separate deadline (out by the cut-off, not now), and turns to Exit only from 15:00 / 23:00
        if exp_today:
            deadline = "12:45" if v != "EXIT" else ""
            ahead = "expires today, Groww closes it at 1:00 PM" if deadline else ""
        else:
            deadline = ("15:15" if kind == "stocks" else "23:15") if dnote and v != "EXIT" else ""
            ahead = (("holiday ahead" if o["holiday"] else "weekend ahead" if o["gap_days"] > 1 else "expiry close")
                     if deadline and o else "")
        pos.update(verdict=v, why=why, prem=prem, pstop=pstop, pstop_pct=pstop_pct, pstop_why=pstop_why, reach=reach, exp_rule=exp_rule, decay=dnote if v != "EXIT" else "", deadline=deadline, ahead=ahead, entry_u=entry, stop=stop, t1=lv["t1"], target=lv["target"], t1_hit=t1_hit,
                   ref_note=(None if it["type"] in ("EQ", "FUT") else
                             f"Levels are on {name}'s price; {entry:,.2f} was its price when the dashboard first saw this position."))
        out.append(pos)
    if changed:
        try:
            CACHE.mkdir(exist_ok=True)
            path.write_text(json.dumps(refs))
        except OSError:
            pass
    order = {"EXIT": 0, "BOOK_PROFIT": 1, "EXIT_BY_CLOSE": 2, "CONSIDER_EXIT": 2, "TIGHTEN": 3, "HOLD": 4}
    out.sort(key=lambda p: order.get(p["verdict"], 5))
    return {"positions": out, "error": err}
