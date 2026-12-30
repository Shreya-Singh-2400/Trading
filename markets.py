"""
Reads for the Commodities and Stocks sections: news + chart, a trade only when both agree.

Commodities (MCX: crude oil, natural gas, gold, silver), nearest futures contract:
  chart  up when price is 0.2%+ above today's open, in the top 35% of today's range and not lower than
         15 min ago (Groww has no MCX candle history, so: live OHLC + our own minute-by-minute record)
  news   net tone of the last 8 h of headlines (topic_news.mood)
  trade  both up -> buy the near-the-money CALL option; both down -> PUT; otherwise no trade
  levels stop at today's low (high), at most 1.5% away; target 1.5x the risk

Stocks (NSE F&O stocks, intraday):
  news   headlines naming the company in the last 24 h, with their tone
  chart  up when price is 0.3%+ above today's open and in the top 30% of today's range; down mirrored
  trade  news and chart agree -> intraday Buy (or Sell / short); stop at today's low (high), target 1.5x
"""

import json
import re
import time
from pathlib import Path

import pandas as pd

import config
import instruments
import topic_news

COMMODITIES = {
    "CRUDEOIL": {"name": "Crude oil", "unit": "₹/barrel"},
    "NATURALGAS": {"name": "Natural gas", "unit": "₹/mmBtu"},
    "GOLD": {"name": "Gold", "unit": "₹/10 g"},
    "SILVER": {"name": "Silver", "unit": "₹/kg"},
}
MCX_OPEN, MCX_CLOSE = (9, 0), (23, 30)
REWARD_RISK = 1.5
MAX_RISK_PCT = 3.0
MIN_STOP_ATR = 0.5           # stock stop at least half its average daily range from the price...
MIN_STOP_PCT = 0.6           # ...and at least 0.6%
MIN_COMMODITY_RISK = 0.5     # and at least 0.5%
MAX_COMMODITY_RISK = 1.5     # stop at most 1.5% from the price (else the day's low / high)
CACHE = Path(__file__).resolve().parent / ".cache"


def _ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def _atr(df, n=14):
    h, l, c = df["high"], df["low"], df["close"]
    tr = pd.concat([h - l, (h - c.shift(1)).abs(), (l - c.shift(1)).abs()], axis=1).max(axis=1)
    return float(tr.tail(n).mean())


def levels(entry, stop, side):
    """Entry, how far to chase, two targets and the exit plan for a trade (side +1 buy, -1 sell)."""
    risk = abs(entry - stop)
    return {"entry": entry, "chase": entry + side * 0.25 * risk, "t1": entry + side * risk,
            "target": entry + side * REWARD_RISK * risk}


def mcx_open(now):
    return now.weekday() < 5 and MCX_OPEN <= (now.hour, now.minute) < MCX_CLOSE


TICKS = {}            # key -> [(epoch, price)]: our own minute-by-minute record (Groww has no MCX candles)


def _ticks(key, now, ltp):
    """Record today's price about once a minute (kept on disk for the day) and return the list."""
    import time as _t
    day = now.strftime("%Y-%m-%d")
    path = CACHE / f"mcx_ticks_{key}_{day}.json"
    t = TICKS.get(key)
    if t is None:
        try:
            t = json.loads(path.read_text())
        except (OSError, ValueError):
            t = []
        TICKS[key] = t
    if ltp and (not t or _t.time() - t[-1][0] >= 50):
        t.append([_t.time(), float(ltp)])
        CACHE.mkdir(exist_ok=True)
        path.write_text(json.dumps(t[-900:]))
    return t


def commodity(provider, key, now):
    """
    Everything the Commodities card needs for one commodity, or {"error": ...}.
    Groww's candle history covers only stocks and F&O, not MCX, so the chart read uses today's
    open / high / low from Groww's live OHLC plus the last 15 minutes of our own price record.
    """
    import time as _t
    info = COMMODITIES[key]
    df_i = instruments.load(provider)
    fut, opts = instruments.mcx_contracts(df_i, key, now.date())
    if not fut:
        return {"key": key, "name": info["name"], "error": "Couldn't find its MCX futures contract in Groww's instrument list."}
    sym = fut.get("trading_symbol")
    out = {"key": key, "name": info["name"], "unit": info["unit"], "contract": sym,
           "expiry": str(fut.get("expiry_date"))[:10], "lot": fut.get("lot_size")}
    bar, ltp, err = {}, None, None
    try:
        bar = provider.ohlc("COMMODITY", "MCX", [sym]).get(sym) or {}
        ltp = provider.ltps("COMMODITY", "MCX", [sym]).get(sym)
    except Exception as exc:
        err = str(exc)[:120]
    if not bar.get("open") or not ltp:          # fall back to the full quote (also has the day's OHLC)
        try:
            q = provider._call("get_quote", exchange="MCX", segment="COMMODITY", trading_symbol=sym) or {}
            qo = q.get("ohlc") or {}
            if isinstance(qo, str):
                import ast
                qo = ast.literal_eval(qo)
            bar = {k: float(qo[k]) for k in ("open", "high", "low", "close") if isinstance(qo.get(k), (int, float))} or bar
            ltp = ltp or q.get("last_price")
        except Exception as exc:
            err = err or str(exc)[:120]
    if err and not ltp:
        return {**out, "error": f"Couldn't read its price from Groww: {err}"}
    if not ltp or not bar.get("open"):
        return {**out, "error": "Groww has no live price for it right now (MCX opens at 9:00)."}
    o, hi, lo = bar["open"], max(bar.get("high") or ltp, ltp), min(bar.get("low") or ltp, ltp)
    pc = bar.get("close")                       # Groww's OHLC close = the previous session's close
    ticks = _ticks(key, now, ltp)
    ago = [p for ts, p in ticks if _t.time() - ts >= 15 * 60]
    p15 = ago[-1] if ago else None
    rng = hi - lo
    pos = (ltp - lo) / rng if rng > 0 else 0.5
    from_open = (ltp / o - 1) * 100
    mom = None if p15 is None else (ltp / p15 - 1) * 100
    up = from_open >= 0.2 and pos >= 0.65 and (mom is None or mom >= 0)
    down = from_open <= -0.2 and pos <= 0.35 and (mom is None or mom <= 0)
    chart = 1 if up else -1 if down else 0
    heads, news_err = topic_news.commodity(key)
    try:
        import ai_news
        ai = ai_news.labels(heads, "MCX commodities", "CRUDEOIL (crude oil); NATURALGAS (natural gas); GOLD (gold); SILVER (silver)")
        read = []
        for h in heads:
            lab = ai.get(h["title"])
            if lab and lab["about"] and key not in lab["about"]:
                continue                                  # the AI says it isn't about this commodity
            if lab:      # the AI's reading of direction / reason, even when it names no commodity
                h = dict(h, tone={"up": 1, "down": -1}.get(lab["dir"], 0), kind="cause" if lab["reason"] else "report", ai=lab)
            read.append(h)
        # Same rule as stocks: once the AI has read the headlines, a keyword-only "reason" on one it
        # hasn't read yet doesn't count as a reason
        if any(h.get("ai") for h in read):
            read = [h if h.get("ai") or h.get("kind") != "cause" else dict(h, kind="report") for h in read]
        heads = read
    except Exception:
        pass
    nside, nup, ndown, ndet = topic_news.mood(heads)
    try:
        nxt, live_ev, _ = topic_news.events_for(key, now)
    except Exception:
        nxt, live_ev = None, None
    out.update(ltp=ltp, open=o, high=hi, low=lo, prev_close=pc, chg_pct=(ltp / pc - 1) * 100 if pc else None,
               from_open=from_open, pos=pos, mom15=mom, chart=chart, news_side=nside, news_up=nup, news_down=ndown,
               headlines=heads[:8], news_error=news_err, next_event=nxt, live_event=live_ev,
               spark=[p for _, p in ticks[-90:]], asof=now.strftime("%H:%M"))

    if chart == 1 and nside == 1:
        action, stop = "BUY_CALL", min(max(lo, ltp * (1 - MAX_COMMODITY_RISK / 100)), ltp * (1 - MIN_COMMODITY_RISK / 100))
    elif chart == -1 and nside == -1:
        action, stop = "BUY_PUT", max(min(hi, ltp * (1 + MAX_COMMODITY_RISK / 100)), ltp * (1 + MIN_COMMODITY_RISK / 100))
    else:
        action, stop = "NO_TRADE", None
    lv = levels(ltp, stop, 1 if action == "BUY_CALL" else -1) if stop else {}
    target = lv.get("target")
    out.update(lv)
    why = _commodity_why(chart, nside, nup, ndown, ndet)
    if live_ev and action != "NO_TRADE":     # prices jump both ways around big scheduled data
        action, stop, target = "NO_TRADE", None, None
        for k in ("entry", "chase", "t1"):
            out.pop(k, None)
        why = (f"Sitting out: {live_ev['currency']} {live_ev['title']} at {live_ev['time']:%H:%M} "
               f"({'in' if live_ev['minutes'] > 0 else 'was'} {abs(live_ev['minutes']):.0f} min"
               f"{'' if live_ev['minutes'] > 0 else ' ago'}). " + why)
    out.update(action=action, stop=stop, target=target, why=why)
    if action != "NO_TRADE" and opts is not None and len(opts):
        side = "CE" if action == "BUY_CALL" else "PE"
        o2 = opts[opts["instrument_type"].str.upper() == side].copy()
        if len(o2) and "strike_price" in o2:
            o2["dist"] = (o2["strike_price"] - ltp).abs()
            pick = o2.sort_values("dist").iloc[0].to_dict()
            prem = None
            try:
                prem = provider.ltps("COMMODITY", "MCX", [pick["trading_symbol"]]).get(pick["trading_symbol"])
            except Exception:
                pass
            out["option"] = {"trading_symbol": pick["trading_symbol"], "strike": pick.get("strike_price"), "side": side,
                             "expiry": str(pick.get("expiry_date"))[:10], "lot": pick.get("lot_size"), "premium": prem}
    return out


def _commodity_why(chart, nside, nup, ndown, det=None):
    c = {1: "the price is rising (above today's open, near the day's high, up over 15 min)",
         -1: "the price is falling (below today's open, near the day's low, down over 15 min)",
         0: "the price has no clear direction today"}[chart]
    det = det or {}
    if det.get("ai"):
        # weighted by the AI's reading: headlines with a reason count more than price reports
        ur, dr = det.get("up_reason", 0), det.get("down_reason", 0)
        tally = (f"{nup} up ({ur} with a reason) vs {ndown} down ({dr} with a reason); "
                 f"weighted {det.get('up_w', 0):g} vs {det.get('down_w', 0):g}, last 8 h")
    else:
        tally = f"{nup} up vs {ndown} down headlines, last 8 h"
    n = (f"news leans up ({tally})" if nside == 1 else f"news leans down ({tally})" if nside == -1 else
         f"news is mixed ({tally})" if (nup or ndown) else "no clear news")
    if chart and chart == nside:
        return f"News and chart agree: {n}, and {c}."
    if chart and nside and chart != nside:
        return f"News and chart disagree: {n}, but {c}. No trade."
    return f"Not both agreeing yet: {n}; {c}."


# ============================================================
# Stocks
# ============================================================

GENERIC = {"tata", "bajaj", "adani", "hindustan", "state", "bank", "indian", "bharat", "national", "united", "power",
           "the", "ultratech", "jsw", "hdfc", "icici", "axis", "kotak", "larsen", "mahindra", "bharti", "aditya",
           "godrej", "sun", "torrent", "dr", "dr.", "max", "page", "zydus", "apollo",
           # ordinary words that are also the first word of a company name ("Asian markets" isn't Asian Paints)
           "asian", "oil", "central", "union", "global", "life", "home", "eternal", "great", "info", "punjab"}
STOP_WORDS = {"limited", "ltd", "ltd.", "india", "industries", "corporation", "company", "co", "enterprises", "and", "&"}


def _patterns(sym, name):
    words = [w for w in re.split(r"[\s,]+", str(name)) if w and w.lower() not in STOP_WORDS]
    if words and words[0].lower() in GENERIC and len(words) > 1:
        core = " ".join(words[:2])
    else:
        core = words[0] if words else sym
    pats = {sym.lower()}
    if len(core) >= 4:
        pats.add(core.lower())
    return [re.compile(rf"\b{re.escape(p)}\b") for p in pats]


def _prev_closes(provider, syms, today, per_read=40):
    """{symbol: {"prev": yesterday's close, "atr": average daily range (14 days)}}, from daily candles,
    cached for the day; at most per_read new ones each read (Groww's limits)."""
    path = CACHE / f"stock_daily_{today}.json"
    try:
        have = json.loads(path.read_text())
    except (OSError, ValueError):
        have = {}
    new = 0
    for s_ in syms:
        if (s_ in have and (have[s_] is None or "closes" in have[s_])) or new >= per_read:
            continue
        v = None
        try:
            d = provider.candles("NSE", "CASH", f"NSE-{s_}", 1440, 30)
            d = d[pd.to_datetime(d["timestamp"]).dt.date.astype(str) < today]
            if len(d) >= 2:
                c = d["close"].astype(float)
                v = {"prev": float(c.iloc[-1]), "atr": round(_atr(d, 14), 2),
                     # the trend before today, from Groww's daily candles
                     "ma20": round(float(c.tail(20).mean()), 2),
                     "chg5": round((c.iloc[-1] / c.iloc[-6] - 1) * 100, 2) if len(c) >= 6 else None,
                     "chg20": round((c.iloc[-1] / c.iloc[0] - 1) * 100, 2), "days": int(len(c)),
                     # last 10 closes by date: to check how far it moved since a headline
                     "closes": {str(pd.to_datetime(t).date()): round(float(x), 2)
                                for t, x in zip(d["timestamp"].tail(10), c.tail(10))}}
        except Exception:
            v = None
        have[s_] = v
        new += 1
    if new:
        CACHE.mkdir(exist_ok=True)
        path.write_text(json.dumps(have))
    return have


_EARLY = {}      # symbol -> (date, side): stocks put on the early list today


_PAUSE = {}


def _pause_stop(provider, r, now):
    """When today's low (high) is too far for an intraday stop: the low (high) of the last hour of 5-minute
    candles, if it's 0.4-3% away. Entry only on a break of today's high (low). Returns the fields to set."""
    import pandas as pd
    key = (r["symbol"], now.strftime("%H:%M")[:4])          # read again at most every 10 minutes
    if key not in _PAUSE:
        try:
            c = provider.candles("NSE", "CASH", f"NSE-{r['symbol']}", 5, 1)
            ts = pd.to_datetime(c["timestamp"])
            if getattr(ts.dt, "tz", None) is not None:
                ts = ts.dt.tz_localize(None)
            _PAUSE[key] = c[ts.dt.date == now.date()].tail(12)
        except Exception:
            _PAUSE[key] = None
    c = _PAUSE[key]
    if c is None or len(c) < 4:
        return None
    side = r["chart"]
    ltp = r["ltp"]
    stop = float(c["low"].min()) if side > 0 else float(c["high"].max())
    risk = (ltp - stop) * side / ltp * 100
    if not 0.4 <= risk <= MAX_RISK_PCT:
        return None
    trigger = r["high"] if side > 0 else r["low"]
    entry = max(trigger, ltp) if side > 0 else min(trigger, ltp)
    lv = levels(entry, stop, side)
    risk_e = (entry - stop) * side / entry * 100
    if risk_e > MAX_RISK_PCT:
        return None
    return dict(stop=stop, risk_pct=risk_e, entry_above=trigger, pause_stop=True, **lv,
                note=(f"Today's {'low' if side > 0 else 'high'} is {r['risk_pct']:.1f}% away, so the stop is under the "
                      f"latest pause instead ({stop:,.2f}, the last hour's {'low' if side > 0 else 'high'}). "
                      f"Enter only {'above' if side > 0 else 'below'} {trigger:,.2f} (today's "
                      f"{'high' if side > 0 else 'low'}): the move has to carry on first."))


def _suggest_contracts(provider, trades, now):
    """For each stock trade: the option to use (strike nearest the price, an expiry with 3+ sessions left),
    its premium now, what it costs a lot, and its rough premium at the stop and targets. Also the strike
    beyond which an option barely gains on this trade (past Target 2)."""
    import my_positions
    df = instruments.load(provider)
    picks = {}
    for t in trades:
        if t.get("fo_ban"):
            continue                       # no new F&O positions allowed today
        typ = "CE" if t["action"] == "BUY" else "PE"
        c = instruments.stock_option(df, t["symbol"], t["ltp"], typ, now.date())
        if c:
            picks[t["symbol"]] = dict(c, type=typ)
    if not picks:
        return
    # Budget candidates: strikes from the price out to Target 2 (further ones barely gain on this trade)
    tmap = {t["symbol"]: t for t in trades}
    for sym, c in picks.items():
        t = tmap[sym]
        lo, hi = sorted((t["ltp"], t.get("target") or t["ltp"]))
        c["cands"] = [(ts, k) for ts, k in c.pop("chain", []) if lo - 1 <= k <= hi or ts == c["trading_symbol"]]
    want = sorted({ts for c in picks.values() for ts, _ in c["cands"]} | {c["trading_symbol"] for c in picks.values()})
    prem = {}
    for i in range(0, len(want), 50):
        try:
            prem.update(provider.ltps("FNO", "NSE", want[i:i + 50]))
        except Exception:
            pass
    for t in trades:
        c = picks.get(t["symbol"])
        if not c:
            continue
        p = prem.get(c["trading_symbol"])
        c["premium"] = p
        if p and c["lot"]:
            c["cost"] = round(p * c["lot"])
        if p:
            for k in ("stop", "t1", "target"):
                lvl = t.get(k)
                if lvl:
                    c[f"at_{k}"] = my_positions.premium_at(p, t["ltp"], lvl, c["strike"], c["expiry"].isoformat(),
                                                           c["type"], now)
        c["too_far"] = t.get("target")   # strikes past Target 2 gain little on this trade
        # Within budget: the strike nearest the price whose one lot fits, that still moves with the stock
        # (delta at least CHEAPEST_DELTA) and isn't past Target 2
        c["budget"] = config.STOCK_BUDGET
        fit = None
        cheapest = None
        for ts, k in sorted(c.pop("cands", []), key=lambda x: abs(x[1] - t["ltp"])):
            pk = prem.get(ts)
            if not (pk and c["lot"]):
                continue
            d = my_positions.delta_of(pk, t["ltp"], k, c["expiry"].isoformat(), c["type"], now)
            if d is not None and abs(d) < config.CHEAPEST_DELTA:
                continue
            cost = pk * c["lot"]
            if cheapest is None or cost < cheapest[2]:
                cheapest = (ts, k, cost)
            if cost <= config.STOCK_BUDGET:
                fit = {"trading_symbol": ts, "strike": k, "premium": pk, "cost": round(cost),
                       "at_t1": my_positions.premium_at(pk, t["ltp"], t["t1"], k, c["expiry"].isoformat(), c["type"], now)
                       if t.get("t1") else None}
                break
        c["fit"] = fit
        c["cheapest_ok"] = round(cheapest[2]) if cheapest else None
        t["contract"] = c


def priced_in(hits, side, ltp, dd, now):
    """Has the market already moved on this news? The move since the last close before the oldest
    headline that points this way, in the stock's normal daily ranges (ATR).
    {'state': 'priced'|'partly'|'not_yet', 'move_pct', 'atrs', 'since'} or None."""
    from datetime import datetime as _dt
    closes = dd.get("closes") or {}
    atr = dd.get("atr")
    ts = [h["ts"] for h in hits if h.get("ts") and h.get("tone") == side]
    if not (closes and atr and ts and side):
        return None
    t0 = _dt.fromtimestamp(min(ts), topic_news.news.IST).replace(tzinfo=None)
    # a session's close counts only if it ended before the headline
    before = [d for d in sorted(closes) if _dt.fromisoformat(d).replace(hour=15, minute=30) <= t0]
    if not before:
        return None
    ref_day = before[-1]
    ref = closes[ref_day]
    move = (ltp - ref) * side
    atrs = move / atr
    state = "priced" if atrs >= 1.0 else "partly" if atrs >= 0.4 else "not_yet"
    return {"state": state, "move_pct": round(move / ref * 100, 2), "atrs": round(atrs, 2), "since": ref_day}


def stocks(provider, now):
    """Intraday read of every F&O stock: trades where news and chart agree, plus news without confirmation."""
    df_i = instruments.load(provider)
    lst = instruments.fno_stocks(df_i)
    if not lst:
        return {"error": "Couldn't load the list of F&O stocks from Groww."}
    syms = [s for s, _ in lst]
    names = dict(lst)
    try:
        bars = provider.ohlc("CASH", "NSE", syms)
        last = provider.ltps("CASH", "NSE", syms)
    except Exception as exc:
        return {"error": f"Couldn't read stock prices from Groww: {str(exc)[:120]}"}
    today = now.strftime("%Y-%m-%d")
    prevs = _prev_closes(provider, syms, today)
    heads, news_err = topic_news.stocks()
    try:
        filings, filings_err = topic_news.nse_filings()
    except Exception as exc:
        filings, filings_err = [], str(exc)[:120]
    heads = heads + filings
    # News from the last 24 h counts, and after a weekend or holiday everything since the last trading
    # day's 09:00; anything before the previous close is marked (and checked: has the price moved on it?)
    last_close = topic_news.since_last_close(now)
    day_ago = min(now.timestamp() - 24 * 3600, topic_news.since_prev_session_open(now))
    heads = [dict(h, before_close=bool(h.get("ts") and h["ts"] < last_close))
             for h in heads if not h.get("ts") or h["ts"] >= day_ago]
    # The AI reads each headline once (in the background): which stocks it's really about, which way,
    # whether it gives a reason; keyword reading is used until then, or without an AI key
    import ai_news
    try:
        ai = ai_news.labels(heads, "NSE F&O stocks", "; ".join(f"{s_} ({names.get(s_, s_)})" for s_ in syms))
    except Exception:
        ai = {}
    mentions = {}
    for s in syms:
        pats = _patterns(s, names.get(s, s))
        hits = []
        for h in heads:
            lab = ai.get(h["title"])
            if any(p.search(h["title"].lower()) for p in pats) or (lab and s in lab["about"]):
                h2 = ai_news.apply(h, lab, s)
                if h2 is not None:
                    hits.append(h2)
        if hits:
            mentions[s] = hits
    # The stock model (trained across all F&O stocks on daily candles): P(closes above today's open)
    try:
        import stock_model
        mprobs, mrep = stock_model.live_probs(bars, now.date())
    except Exception:
        mprobs, mrep = {}, None
    m_edge = bool(mrep and mrep.get("edge"))
    rows = []
    for s in syms:
        b, ltp = bars.get(s) or {}, last.get(s)
        if not ltp or not b.get("open") or not b.get("high") or not b.get("low"):
            continue
        o, hi, lo = b["open"], max(b["high"], ltp), min(b["low"], ltp)
        rng = hi - lo
        pos = (ltp - lo) / rng if rng > 0 else 0.5
        from_open = (ltp / o - 1) * 100
        dd = prevs.get(s) or {}
        pc, atr_d = dd.get("prev"), dd.get("atr")
        chart = 1 if (from_open >= 0.3 and pos >= 0.7) else -1 if (from_open <= -0.3 and pos <= 0.3) else 0
        hits = mentions.get(s) or []
        up = sum(1 for h in hits if h["tone"] > 0)
        down = sum(1 for h in hits if h["tone"] < 0)
        nside = 1 if up > down else -1 if down > up else 0
        # Early: AI-read news with a real reason and clear strength, not priced in, while the chart hasn't moved
        strong = [h for h in hits if h.get("ai") and h["ai"]["reason"] and h["ai"]["strength"] >= 2
                  and not h["ai"]["priced_in"] and h["ai"].get("scope", "company") == "company"
                  and h["tone"] == nside and nside]
        early = nside if (strong and chart == 0) else 0
        if early:
            _EARLY[s] = (now.date(), early)
        was_early = bool(chart and _EARLY.get(s) == (now.date(), chart))
        # Trend before today (daily candles): +1 up, -1 down, 0 mixed. Up = last close above its 20-day
        # average and higher than 5 days ago; down mirrored
        trend = 0
        if dd.get("ma20") and dd.get("chg5") is not None:
            if dd["prev"] > dd["ma20"] and dd["chg5"] > 0:
                trend = 1
            elif dd["prev"] < dd["ma20"] and dd["chg5"] < 0:
                trend = -1
        side_hits = [h for h in hits if h["tone"] == (1 if up > down else -1 if down > up else 0)]
        # A reason counts when the AI read it as one; keyword-only "causes" count only when the AI read none
        # of this stock's headlines (otherwise an unread headline could make the card say "gives a reason"
        # while every headline shown says "price report only")
        ai_read = any(h.get("ai") for h in hits)
        # ...and only news about the company itself: "banks lead losses" or "Sensex dips" is a reason for the
        # whole sector or market, not for this stock in particular
        causes = [h for h in side_hits if h.get("kind") == "cause"
                  and ((h.get("ai") or {}).get("scope", "company") == "company" if h.get("ai") else not ai_read)]
        own = [h for h in side_hits if (h.get("ai") or {}).get("scope", "company") == "company"]
        broad = [h["ai"]["scope"] for h in side_hits if (h.get("ai") or {}).get("scope") in ("sector", "market")]
        broad_only = ("sector" if "sector" in broad else "market") if (side_hits and not own and broad) else None
        pin = priced_in(hits, nside, ltp, dd, now) if nside else None
        row = {"news_side": nside, "priced": pin, "early": early, "early_why": (strong[0]["ai"]["why"] if early else ""), "was_early": was_early,
               "old_news_only": bool(hits) and all(h.get("before_close") for h in hits),
               # the AI read every headline as already priced in (a separate thing from the news being old)
               "ai_priced_in": bool(hits) and all(h.get("ai_priced_in") for h in hits)
                               and not all(h.get("before_close") for h in hits),
               "trend": trend, "chg5": dd.get("chg5"), "chg20": dd.get("chg20"), "ma20": dd.get("ma20"),
               "has_cause": bool(causes), "broad_only": broad_only,
               "symbol": s, "name": names.get(s, s), "ltp": ltp, "open": o, "high": hi, "low": lo, "pos": pos,
               "from_open": from_open, "chg_pct": (ltp / pc - 1) * 100 if pc else None, "chart": chart,
               "news_side": nside,
               # the headline that gives the reason is always among the three shown
               "headlines": (causes[:1] + [h for h in hits if not causes or h is not causes[0]])[:3]}
        if chart and chart == nside:
            stop = lo if chart == 1 else hi
            # Room to breathe: at least half a normal day's range (or 0.6%) from the price, so ordinary
            # noise doesn't hit the stop; the targets scale with it
            room = max(MIN_STOP_ATR * (atr_d or 0), MIN_STOP_PCT / 100 * ltp)
            stop = min(stop, ltp - room) if chart == 1 else max(stop, ltp + room)
            row.update(action="BUY" if chart == 1 else "SELL", stop=stop, atr_day=atr_d, **levels(ltp, stop, chart))
            row["risk_pct"] = abs(ltp - stop) / ltp * 100
            # How strong: a headline with a reason (not just a price report) and the trend before today
            # pointing the same way each add a point
            score = (1 if row["has_cause"] else 0) + (1 if trend == chart else -1 if trend == -chart else 0)
            # Late: it has already moved about a full normal day's range from the open, so the easy part is likely done
            atr_d = dd.get("atr")
            if atr_d and o:
                moved = (ltp - o) * chart / atr_d
                if moved >= 0.9:
                    row["late"] = (f"Late: already {row['from_open']:+.1f}% from the open, about {moved:.1f}× a normal "
                                   "day's move: the easy part is likely done.")
                    score -= 1
            if pin and pin["state"] == "priced":
                score -= 1                     # it has already moved a full normal day its way since the news
            if pin and pin["state"] == "not_yet":
                row["old_news_only"] = False   # checked: older news, but the price hasn't moved on it yet
            pm = mprobs.get(s)
            if pm is not None:
                m_view = 1 if pm >= 0.55 else -1 if pm <= 0.45 else 0
                row["model_p"] = pm
                if m_edge:
                    score += 1 if m_view == chart else -1 if m_view == -chart else 0
            row["strength"] = "Strong" if score >= 2 else "Weaker" if score <= -1 or (score == 0 and not row["has_cause"]
                                                                                       and trend != chart) else "Fair"
            parts = ["news gives a reason" if row["has_cause"] else "news only reports the price move"]
            if trend == chart:
                parts.append(f"the trend before today agrees ({dd.get('chg5'):+.1f}% in 5 days, "
                             f"{'above' if chart > 0 else 'below'} its 20-day average)")
            elif trend == -chart:
                parts.append(f"against the trend before today ({dd.get('chg5'):+.1f}% in 5 days, "
                             f"{'below' if chart > 0 else 'above'} its 20-day average)")
            else:
                parts.append("no clear trend before today")
            if pm is not None:
                p_side = pm if chart > 0 else 1 - pm
                parts.append(f"model: {p_side:.0%} chance it closes {'above' if chart > 0 else 'below'} today's open"
                             + ("" if m_edge else " (no proven edge yet, not counted)"))
            row["strength_why"] = "; ".join(parts)
        rows.append(row)
    for r in rows:                     # stop more than 3% away: too wide for an intraday trade
        if r.get("action") and r["risk_pct"] > MAX_RISK_PCT:
            # Try the low (high) of the latest pause instead: the last hour of 5-minute candles. Then the
            # trade is only taken on a break of today's high (low), with the stop under that pause
            p = _pause_stop(provider, r, now)
            if p:
                r.update(p)
                continue
            r["note"] = (f"News and chart agree ({'up' if r['chart'] > 0 else 'down'}), but today's "
                         f"{'low' if r['chart'] > 0 else 'high'} is {r['risk_pct']:.1f}% away: too wide a stop for intraday.")
            for k in ("action", "stop", "target", "risk_pct"):
                r.pop(k, None)
    # NSE's F&O ban list: no new F&O positions in these today (shares still trade)
    try:
        import fo_ban
        ban = fo_ban.get()
    except Exception as exc:
        ban = {"symbols": [], "error": str(exc)[:100]}
    banned = set(ban.get("symbols") or [])
    for r in rows:
        r["fo_ban"] = r["symbol"] in banned
        # Only whole-sector / whole-market news behind it: not a trade on this stock (it shows in the news pane)
        if r.get("broad_only") and r.get("action") and not r["fo_ban"]:
            r["note"] = (f"Chart and news agree ({'up' if r['action'] == 'BUY' else 'down'}), but the news is about the "
                         f"whole {r['broad_only']}, not {r['symbol']} itself: it's moving with the group.")
            for k in ("action", "stop", "target", "t1", "entry", "risk_pct", "strength", "strength_why", "late"):
                r.pop(k, None)
            continue
        # A banned stock can't be traded in options today, so it isn't a trade: it goes to the
        # "chart not confirming" pane, with what the news and chart said kept as a note
        if r["fo_ban"] and r.get("action"):
            r["note"] = (f"News and chart agree ({'up' if r['action'] == 'BUY' else 'down'}): it would be a trade, "
                         f"but the F&O ban blocks new options today.")
            for k in ("action", "stop", "target", "t1", "entry", "risk_pct", "strength", "strength_why", "late"):
                r.pop(k, None)
    rank = {"Strong": 0, "Fair": 1, "Weaker": 2}
    trades = sorted([r for r in rows if r.get("action")],
                    key=lambda r: (rank.get(r.get("strength"), 1), -abs(r["from_open"])))
    watch = sorted([r for r in rows if r["headlines"] and not r.get("action")],
                   key=lambda r: (0 if r.get("early") else 1, -abs(r["from_open"])))
    movers = sorted(rows, key=lambda r: -abs(r["from_open"]))[:10]
    trades = trades[:12]
    try:
        _suggest_contracts(provider, trades, now)
    except Exception:
        pass
    try:
        import breakout
        breaks = breakout.check(provider, [r for r in rows if not r.get("fo_ban") and not r.get("broad_only")], now, levels)
    except Exception:
        breaks = []
    return {"model": mrep, "fo_ban": ban, "breakouts": breaks, "trades": trades, "watch": watch[:12], "movers": movers, "scanned": len(rows), "listed": len(syms),
            "news_count": len(heads) - len(filings), "filings_count": len(filings), "filings_error": filings_err,
            "news_error": news_err, "asof": now.strftime("%H:%M"), "ai_status": ai_news.status()}
