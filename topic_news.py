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
            "climb", "climbs", "spike", "highest", "record high", "upgrade", "beats", "wins order", "bags order",
            "order win", "buyback", "bonus", "dividend", "approval", "outperform", "strong demand", "supply cut",
            "output cut", "production cut", "sanctions", "attack", "strike on", "disruption", "tension", "escalat",
            "safe haven", "rate cut", "weaker dollar", "dollar falls", "inventory draw", "stockpile draw", "cold snap",
            "heatwave", "upper circuit", "52-week high"]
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
            r = requests.get(url, headers=news.UA, timeout=10)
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
                items.append({"source": source, "title": title, "link": (it.findtext("link") or "").strip(), "ts": ts})
        except Exception as exc:
            errors.append(f"{source}: {str(exc)[:80]}")
    if not items:
        raise RuntimeError("; ".join(errors) or "no headlines")
    return items


def tone(title):
    t = f" {title.lower()} "
    up = sum(1 for w in UP_WORDS if re.search(rf"\b{re.escape(w)}", t))
    down = sum(1 for w in DOWN_WORDS if re.search(rf"\b{re.escape(w)}", t))
    return 1 if up > down else -1 if down > up else 0


def _recent(items, hours=24, limit=40):
    cutoff = time.time() - hours * 3600
    seen, out = set(), []
    for h in sorted(items or [], key=lambda h: h.get("ts") or 0, reverse=True):
        key = h["title"].lower()[:70]
        if key in seen or (h.get("ts") and h["ts"] < cutoff):
            continue
        seen.add(key)
        out.append({**h, "time": datetime.fromtimestamp(h["ts"], news.IST).strftime("%H:%M") if h.get("ts") else "",
                    "tone": tone(h["title"])})
    return out[:limit]


def commodity(key):
    """(headlines with tone, error) for one commodity. Refreshed at most every 10 minutes."""
    data, err, _ = news._cached(f"news_{key.lower()}", 600, lambda: _fetch([("Google News", _google(FEEDS[key]))]))
    return _recent(data, 24, 15), err


def stocks():
    """(headlines with tone, error) about Indian stocks. Refreshed at most every 10 minutes."""
    data, err, _ = news._cached("news_stocks", 600,
                                lambda: _fetch(STOCK_FEEDS + [("Google News", _google(FEEDS["STOCKS"]))]))
    return _recent(data, 24, 120), err


def mood(headlines, last_hours=8):
    """Net tone of the recent headlines: (+1/-1/0, up count, down count)."""
    cutoff = time.time() - last_hours * 3600
    recent = [h for h in headlines if not h.get("ts") or h["ts"] >= cutoff]
    up = sum(1 for h in recent if h["tone"] > 0)
    down = sum(1 for h in recent if h["tone"] < 0)
    side = 1 if up >= down + 2 or (up and not down) else -1 if down >= up + 2 or (down and not up) else 0
    return side, up, down
