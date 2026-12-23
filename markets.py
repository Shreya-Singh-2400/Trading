"""
Reads for the Commodities and Stocks sections: news + chart, a trade only when both agree.

Commodities (MCX: crude oil, natural gas, gold, silver), nearest futures contract:
  chart  up when price > 21-EMA, 9-EMA > 21-EMA and price above today's open (5-min candles); down mirrored
  news   net tone of the last 8 h of headlines (topic_news.mood)
  trade  both up -> buy the near-the-money CALL option; both down -> PUT; otherwise no trade
  levels stop beyond the last 6 five-minute candles' extreme (+0.25 ATR), target 1.5x the risk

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
CACHE = Path(__file__).resolve().parent / ".cache"


def _ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def _atr(df, n=14):
    h, l, c = df["high"], df["low"], df["close"]
    tr = pd.concat([h - l, (h - c.shift(1)).abs(), (l - c.shift(1)).abs()], axis=1).max(axis=1)
    return float(tr.tail(n).mean())


def mcx_open(now):
    return now.weekday() < 5 and MCX_OPEN <= (now.hour, now.minute) < MCX_CLOSE


def commodity(provider, key, now):
    """Everything the Commodities card needs for one commodity, or {"error": ...}."""
    info = COMMODITIES[key]
    df_i = instruments.load(provider)
    fut, opts = instruments.mcx_contracts(df_i, key, now.date())
    if not fut:
        return {"key": key, "name": info["name"], "error": "Couldn't find its MCX futures contract in Groww's instrument list."}
    sym, gsym = fut.get("trading_symbol"), fut.get("groww_symbol")
    out = {"key": key, "name": info["name"], "unit": info["unit"], "contract": sym,
           "expiry": str(fut.get("expiry_date"))[:10], "lot": fut.get("lot_size")}
    try:
        c5 = provider.candles("MCX", "COMMODITY", gsym, 5, 6)
    except Exception as exc:
        return {**out, "error": f"Couldn't read its candles from Groww: {str(exc)[:120]}"}
    if c5 is None or len(c5) < 30:
        return {**out, "error": "Not enough candles yet."}
    c5 = c5.copy()
    c5["timestamp"] = pd.to_datetime(c5["timestamp"])
    c5["date"] = c5["timestamp"].dt.date
    days = sorted(c5["date"].unique())
    today = c5[c5["date"] == days[-1]]
    prev = c5[c5["date"] == days[-2]] if len(days) > 1 else None
    try:
        ltp = provider.ltps("COMMODITY", "MCX", [sym]).get(sym)
    except Exception:
        ltp = None
    ltp = float(ltp or c5["close"].iloc[-1])
    close = c5["close"]
    e9, e21 = float(_ema(close, 9).iloc[-1]), float(_ema(close, 21).iloc[-1])
    atr = _atr(c5)
    o = float(today["open"].iloc[0])
    pc = float(prev["close"].iloc[-1]) if prev is not None and len(prev) else None
    chart = 1 if (ltp > e21 and e9 > e21 and ltp > o) else -1 if (ltp < e21 and e9 < e21 and ltp < o) else 0
    heads, news_err = topic_news.commodity(key)
    nside, nup, ndown = topic_news.mood(heads)
    try:
        nxt, live_ev, _ = topic_news.events_for(key, now)
    except Exception:
        nxt, live_ev = None, None
    out.update(ltp=ltp, open=o, high=float(today["high"].max()), low=float(today["low"].min()), prev_close=pc,
               chg_pct=(ltp / pc - 1) * 100 if pc else None, ema9=e9, ema21=e21, atr=atr,
               chart=chart, news_side=nside, news_up=nup, news_down=ndown, headlines=heads[:8], news_error=news_err,
               next_event=nxt, live_event=live_ev,
               spark=[float(x) for x in close.tail(60)], asof=str(c5["timestamp"].iloc[-1] + pd.Timedelta(minutes=5))[11:16])

    last6 = c5.tail(6)
    if chart == 1 and nside == 1:
        action, stop = "BUY_CALL", float(last6["low"].min()) - 0.25 * atr
        target = ltp + REWARD_RISK * (ltp - stop)
    elif chart == -1 and nside == -1:
        action, stop = "BUY_PUT", float(last6["high"].max()) + 0.25 * atr
        target = ltp - REWARD_RISK * (stop - ltp)
    else:
        action, stop, target = "NO_TRADE", None, None
    why = _commodity_why(chart, nside, nup, ndown)
    if live_ev and action != "NO_TRADE":     # prices jump both ways around big scheduled data
        action, stop, target = "NO_TRADE", None, None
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


def _commodity_why(chart, nside, nup, ndown):
    c = {1: "the chart is rising (above its 21-EMA and today's open)", -1: "the chart is falling (below its 21-EMA and "
         "today's open)", 0: "the chart has no clear direction"}[chart]
    n = (f"news leans up ({nup} up vs {ndown} down headlines, last 8 h)" if nside == 1 else
         f"news leans down ({ndown} down vs {nup} up headlines, last 8 h)" if nside == -1 else
         f"news is mixed ({nup} up, {ndown} down)" if (nup or ndown) else "no clear news")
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
           "godrej", "sun", "torrent", "dr", "dr.", "max", "page", "zydus", "apollo"}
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
    """Yesterday's closes, cached for the day; at most per_read new ones each read (Groww's limits)."""
    path = CACHE / f"stock_prev_{today}.json"
    try:
        have = json.loads(path.read_text())
    except (OSError, ValueError):
        have = {}
    new = 0
    for s in syms:
        if s in have or new >= per_read:
            continue
        try:
            v = provider.get_prev_close(s, today)
        except Exception:
            v = None
        have[s] = v
        new += 1
    if new:
        CACHE.mkdir(exist_ok=True)
        path.write_text(json.dumps(have))
    return have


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
    mentions = {}
    for s in syms:
        pats = _patterns(s, names.get(s, s))
        hits = [h for h in heads if any(p.search(h["title"].lower()) for p in pats)]
        if hits:
            mentions[s] = hits
    rows = []
    for s in syms:
        b, ltp = bars.get(s) or {}, last.get(s)
        if not ltp or not b.get("open") or not b.get("high") or not b.get("low"):
            continue
        o, hi, lo = b["open"], max(b["high"], ltp), min(b["low"], ltp)
        rng = hi - lo
        pos = (ltp - lo) / rng if rng > 0 else 0.5
        from_open = (ltp / o - 1) * 100
        pc = prevs.get(s)
        chart = 1 if (from_open >= 0.3 and pos >= 0.7) else -1 if (from_open <= -0.3 and pos <= 0.3) else 0
        hits = mentions.get(s) or []
        up = sum(1 for h in hits if h["tone"] > 0)
        down = sum(1 for h in hits if h["tone"] < 0)
        nside = 1 if up > down else -1 if down > up else 0
        row = {"symbol": s, "name": names.get(s, s), "ltp": ltp, "open": o, "high": hi, "low": lo, "pos": pos,
               "from_open": from_open, "chg_pct": (ltp / pc - 1) * 100 if pc else None, "chart": chart,
               "news_side": nside, "headlines": hits[:3]}
        if chart and chart == nside:
            if chart == 1:
                stop = lo
                row.update(action="BUY", stop=stop, target=ltp + REWARD_RISK * (ltp - stop))
            else:
                stop = hi
                row.update(action="SELL", stop=stop, target=ltp - REWARD_RISK * (stop - ltp))
            row["risk_pct"] = abs(ltp - stop) / ltp * 100
        rows.append(row)
    for r in rows:                     # stop more than 3% away: too wide for an intraday trade
        if r.get("action") and r["risk_pct"] > MAX_RISK_PCT:
            r["note"] = (f"News and chart agree ({'up' if r['chart'] > 0 else 'down'}), but today's "
                         f"{'low' if r['chart'] > 0 else 'high'} is {r['risk_pct']:.1f}% away: too wide a stop for intraday.")
            for k in ("action", "stop", "target", "risk_pct"):
                r.pop(k, None)
    trades = sorted([r for r in rows if r.get("action")], key=lambda r: -abs(r["from_open"]))
    watch = sorted([r for r in rows if r["headlines"] and not r.get("action")], key=lambda r: -abs(r["from_open"]))
    movers = sorted(rows, key=lambda r: -abs(r["from_open"]))[:10]
    return {"trades": trades[:12], "watch": watch[:12], "movers": movers, "scanned": len(rows), "listed": len(syms),
            "news_count": len(heads) - len(filings), "filings_count": len(filings), "filings_error": filings_err,
            "news_error": news_err, "asof": now.strftime("%H:%M")}
