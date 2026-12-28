import html as _html
"""
Headlines for the Commodities and Stocks sections, with a simple word-based tone:
  +1 a headline that usually pushes the price up, -1 one that usually pushes it down, 0 unclear.

The tone is a rule of thumb from the words in the headline, not a prediction. A trade is only
suggested when the chart agrees with the news (see markets.py).
"""

import re
import time
from datetime import datetime
from urllib.parse import quote_plus

import news

FEEDS = {
    "CRUDEOIL": "crude oil OR Brent OR WTI OR OPEC OR oil prices",
    # world events that move oil: Trump / Iran / Gulf shipping / Russia sanctions
    "CRUDEOIL_WORLD": "Trump oil OR Trump Iran OR Iran oil OR Hormuz OR Houthi tanker OR Russia oil sanctions OR Saudi oil",
    "NATURALGAS": "natural gas prices OR Henry Hub OR LNG",
    "GOLD": "gold price OR gold prices OR bullion",
    "SILVER": "silver price OR silver prices",
    "STOCKS": "NSE stocks OR Sensex Nifty stocks OR shares surge OR shares fall",
}
STOCK_FEEDS = [
    ("Economic Times", "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms"),
    ("Moneycontrol", "https://www.moneycontrol.com/rss/buzzingstocks.xml"),
    ("Moneycontrol", "https://www.moneycontrol.com/rss/latestnews.xml"),
]

UP_WORDS = ["surge", "surges", "jump", "jumps", "rally", "rallies", "soar", "soars", "gain", "gains", "rise", "rises",
            "climb", "climbs", "spike", "highest", "record high", "upgrade", "beats", "wins order", "bags order", "wins ", "bags ", "secures ",
            "order win", "buyback", "bonus", "dividend", "approval", "outperform", "strong demand", "supply cut",
            "output cut", "production cut", "sanctions", "attack", "strike on", "disruption", "tension", "escalat",
            "safe haven", "rate cut", "weaker dollar", "dollar falls", "inventory draw", "stockpile draw", "cold snap",
            "heatwave", "upper circuit", "52-week high", "blockade", "tankers hit", "tanker attack", "seized",
            "drone strike", "missile", "shut", "outage"]
DOWN_WORDS = ["fall", "falls", "drop", "drops", "slump", "slumps", "plunge", "plunges", "slide", "slides", "decline",
              "declines", "ease", "eases", "tumble", "tumbles", "lowest", "downgrade", "misses", "loss", "probe",
              "raid", "penalty", "fraud", "resigns", "glut", "surplus", "inventory build", "stockpile build",
              "crude inventories rise", "no immediate plan", "ceasefire", "peace", "truce", "stronger dollar",
              "dollar rises", "rate hike", "output hike", "production increase", "mild weather", "lower circuit",
              "52-week low", "weak demand", "sell-off", "selloff"]
# Headlines where a word means the opposite for this commodity
FLIP_FOR = {"GOLD": [], "SILVER": []}


def _google(q):
    return ("https://news.google.com/rss/search?q=" + quote_plus(q + " when:1d") + "&hl=en-IN&gl=IN&ceid=IN:en")


def _fetch(urls):
    import email.utils
    import xml.etree.ElementTree as ET
    import requests
    items, errors = [], []
    for source, url in urls:
        try:
            r = requests.get(url, headers=news.UA, timeout=(3, 8))
            r.raise_for_status()
            for it in ET.fromstring(r.content).iter("item"):
                title = (it.findtext("title") or "").strip()
                if not title:
                    continue
                when = it.findtext("pubDate")
                try:
                    ts = email.utils.parsedate_to_datetime(when).timestamp() if when else None
                except (TypeError, ValueError):
                    ts = None
                items.append({"source": source, "title": _html.unescape(_html.unescape(title)), "link": (it.findtext("link") or "").strip(), "ts": ts})
        except Exception as exc:
            errors.append(f"{source}: {str(exc)[:80]}")
    if not items:
        raise RuntimeError("; ".join(errors) or "no headlines")
    return items


# Headlines that give a reason for a move (results, orders, approvals, ratings, regulators, deals...)
CAUSE_WORDS = ("result", "q1", "q2", "q3", "q4", "profit", "revenue", "earnings", "margin", "guidance", "order", "contract",
               "approval", "approves", "usfda", "fda", "dcgi", "launch", "upgrade", "downgrade", "target price", "rating",
               "brokerage", "acquire", "acquisition", "merger", "stake", "deal", "block deal", "bulk deal", "buyback",
               "dividend", "bonus", "split", "fund raise", "qip", "ipo", "penalty", "fine", "raid", "probe", "sebi", "rbi",
               "ban", "warning letter", "observations", "plant", "capacity", "expansion", "layoff", "resigns", "appoints",
               "ceo", "md ", "promoter", "pledge", "default", "lawsuit", "court", "tariff", "export", "import", "subsidy",
               "license", "licence", "patent", "recall", "strike", "fire", "outage", "rally on", "falls on", "jumps on",
               "slips on", "surges on", "drops on", "after ")
# Price reports: they repeat the chart in words ("Biocon falls 1.46%", "top gainers", "stocks to watch")
REPORT_WORDS = ("stocks today", "stocks to watch", "stocks in focus", "top gainers", "top losers", "gainers and losers",
                "sector stocks", "share price today", "share price live", "stock price today", "vwap", "52-week",
                "buzzing stocks", "trending stocks", "most active", "hot stocks", "stocks to buy", "market live",
                "sensex today", "nifty today", "closing bell", "opening bell", "market wrap")


def kind(title):
    """'cause' if the headline gives a reason for a move, else 'report' (it only reports the price)."""
    t = f" {title.lower()} "
    if any(w in t for w in REPORT_WORDS):
        return "report"
    return "cause" if any(w in t for w in CAUSE_WORDS) else "report"


def tone(title):
    t = f" {title.lower()} "
    if ("gainers" in t and "losers" in t) or ("top gainers" in t and "top losers" in t):
        return 0          # a list of both winners and losers says nothing about one stock
    up = sum(1 for w in UP_WORDS if re.search(rf"\b{re.escape(w)}", t))
    down = sum(1 for w in DOWN_WORDS if re.search(rf"\b{re.escape(w)}", t))
    return 1 if up > down else -1 if down > up else 0


def _when(ts):
    """'10:48' today, 'yesterday 10:48', or '22 Dec 12:42' (the feed's publish time, in IST)."""
    if not ts:
        return ""
    t = datetime.fromtimestamp(ts, news.IST)
    today = datetime.now(news.IST).date()
    if t.date() == today:
        return t.strftime("%H:%M")
    if (today - t.date()).days == 1:
        return t.strftime("yesterday %H:%M")
    return t.strftime("%d %b %H:%M")


def _prev_session(day):
    """The last trading day before `day` (weekends and NSE holidays skipped)."""
    from datetime import timedelta
    try:
        import decay
        hol = decay.holidays()
    except Exception:
        hol = set()
    d = day - timedelta(days=1)
    while d.weekday() >= 5 or d.isoformat() in hol:
        d -= timedelta(days=1)
    return d


def since_last_close(now):
    """Epoch of the previous session's close (15:30 on the last trading day before today): news before it
    was already traded in that session."""
    d = _prev_session(now.date())
    return datetime(d.year, d.month, d.day, 15, 30, tzinfo=news.IST).timestamp()


def since_prev_session_open(now):
    """Epoch of the previous session's 09:00: after a weekend or holiday the news window reaches back to the
    last trading day instead of only 24 h."""
    d = _prev_session(now.date())
    return datetime(d.year, d.month, d.day, 9, 0, tzinfo=news.IST).timestamp()


def _recent(items, hours=24, limit=40):
    cutoff = time.time() - hours * 3600
    seen, out = set(), []
    for h in sorted(items or [], key=lambda h: h.get("ts") or 0, reverse=True):
        key = h["title"].lower()[:70]
        if key in seen or (h.get("ts") and h["ts"] < cutoff):
            continue
        seen.add(key)
        out.append({**h, "time": _when(h.get("ts")),
                    "tone": tone(h["title"]), "kind": kind(h["title"])})
    return out[:limit]


def commodity(key):
    """(headlines with tone, error) for one commodity. Refreshed at most every 10 minutes.
    Crude also gets world news that moves oil (Trump, Iran, Gulf shipping, sanctions)."""
    urls = [("Google News", _google(FEEDS[key]))]
    if f"{key}_WORLD" in FEEDS:
        urls.append(("Google News (world)", _google(FEEDS[f"{key}_WORLD"])))
    data, err, _ = news._cached(f"news_{key.lower()}", 600, lambda: _fetch(urls))
    return _recent(data, 24, 30 if f"{key}_WORLD" not in FEEDS else 40), err


def stocks():
    """(headlines with tone, error) about Indian stocks. Refreshed at most every 10 minutes."""
    data, err, _ = news._cached("news_stocks", 600,
                                lambda: _fetch(STOCK_FEEDS + [("Google News", _google(FEEDS["STOCKS"]))]))
    return _recent(data, 120, 160), err


def _weight(h):
    """How much one headline counts. Read by the AI: its strength (1-3), x1.5 if it gives a reason,
    x0.5 if it only reports the price, x0.5 if already priced in. Keyword-read: 1."""
    a = h.get("ai")
    if not a:
        return 1.0
    w = max(a.get("strength") or 0, 1) * (1.5 if a.get("reason") else 0.5)
    return w * (0.5 if a.get("priced_in") else 1.0)


def mood(headlines, last_hours=8):
    """Net tone of the recent headlines, weighted (see _weight):
    (+1/-1/0, up count, down count, details) where details has the weights and reason counts."""
    cutoff = time.time() - last_hours * 3600
    recent = [h for h in headlines if not h.get("ts") or h["ts"] >= cutoff]
    ups = [h for h in recent if h["tone"] > 0]
    downs = [h for h in recent if h["tone"] < 0]
    uw, dw = sum(map(_weight, ups)), sum(map(_weight, downs))
    side = 1 if (uw - dw >= 1.5 or (uw >= 1 and not dw)) else -1 if (dw - uw >= 1.5 or (dw >= 1 and not uw)) else 0
    det = {"up_w": round(uw, 1), "down_w": round(dw, 1),
           "up_reason": sum(1 for h in ups if (h.get("ai") or {}).get("reason")),
           "down_reason": sum(1 for h in downs if (h.get("ai") or {}).get("reason")),
           "ai": any(h.get("ai") for h in recent), "n": len(recent)}
    return side, len(ups), len(downs), det


# ============================================================
# Scheduled events (Forex Factory) and NSE company filings
# ============================================================

EVENT_WORDS = {
    "CRUDEOIL": ["crude oil inventories", "opec", "eia", "api weekly"],
    "NATURALGAS": ["natural gas storage"],
    "GOLD": [],
    "SILVER": [],
}
BEFORE_MIN, AFTER_MIN = news.EVENT_BEFORE_MIN, news.EVENT_AFTER_MIN


def events_for(key, now):
    """(next relevant event within 24 h, the one inside the no-trade window or None), from Forex Factory.
    Relevant: the commodity's own reports (e.g. US crude inventories) and every high-impact US event."""
    raw, err, _ = news._cached("ff_calendar", 3600, news._fetch_ff)
    evs = news.economic_events(raw, now)
    words = EVENT_WORDS.get(key, [])
    rel = [e for e in evs if any(w in (e["title"] or "").lower() for w in words)
           or (e["currency"] == "USD" and e["impact"] == "High")]
    nxt, live = None, None
    for e in rel:
        mins = (e["time"] - now).total_seconds() / 60
        if -AFTER_MIN <= mins <= BEFORE_MIN and live is None:
            live = {**e, "minutes": mins}
        if 0 <= mins <= 24 * 60 and nxt is None:
            nxt = {**e, "minutes": mins}
    return nxt, live, err


NSE_ALL = "https://www.nseindia.com/api/corporate-announcements?index=equities"


def _fetch_filings():
    s = news._nse_session()
    r = s.get(NSE_ALL, timeout=(3, 5))
    r.raise_for_status()
    out = []
    for a in (r.json() or [])[:300]:
        sym = (a.get("symbol") or "").upper()
        desc = (a.get("desc") or "").strip()
        text = (a.get("attchmntText") or "").strip()
        if not sym or not (desc or text):
            continue
        ts = None
        for k in ("an_dt", "sort_date"):
            try:
                ts = datetime.strptime(str(a.get(k))[:20].strip(), "%d-%b-%Y %H:%M:%S").replace(tzinfo=news.IST).timestamp()
                break
            except (TypeError, ValueError):
                try:
                    ts = datetime.strptime(str(a.get(k))[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=news.IST).timestamp()
                    break
                except (TypeError, ValueError):
                    continue
        title = f"{sym}: {desc}" + (f" ({text[:140]})" if text and text.lower() != desc.lower() else "")
        out.append({"source": "NSE filing", "title": title, "link": a.get("attchmntFile") or "", "ts": ts, "symbol": sym})
    return out


def nse_filings():
    """(latest company announcements filed on NSE, error). Refreshed at most every 15 minutes."""
    data, err, _ = news._cached("nse_filings", 900, _fetch_filings)
    return _recent(data, 120, 400), err
