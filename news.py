"""
News and scheduled events that can move NIFTY / BANKNIFTY.

Sources (fetched from your laptop, cached on disk so the sites aren't hit often):
  - Forex Factory's weekly economic calendar feed: high/medium impact events
    (US CPI, Fed decisions, jobs data, China/Japan/Europe data, ...) with
    forecast / previous / actual. Refreshed at most once an hour.
  - NSE (nseindia.com): trading holidays, and the latest company announcements
    from the heavyweight stocks of each index. Refreshed at most every 30 min.
    NSE often blocks scripted requests; when it does, this section says so and
    everything else keeps working.

How it feeds the signals (rules, not guesses from headlines):
  - Scalp and up-to-30-min: "Sit out" from 15 min before a high-impact event
    until 10 min after it, because prices jump in either direction then.
  - BTST: a warning when a high-impact event falls overnight (after 15:30,
    before the next open), or when the next trading day is an NSE holiday.
Headlines themselves don't change the call; the AI news brief and the chat
read them and explain what they might mean.
"""

import html as _html
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import config

IST = timezone(timedelta(hours=5, minutes=30))
CACHE_DIR = Path(__file__).resolve().parent / ".cache"
UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
}

FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
NSE_HOME = "https://www.nseindia.com"
NSE_HOLIDAYS = "https://www.nseindia.com/api/holiday-master?type=trading"
NSE_ANNOUNCEMENTS = "https://www.nseindia.com/api/corporate-announcements?index=equities&symbol={sym}"

# Currencies whose big events move Indian markets too
CURRENCIES = {"USD", "CNY", "EUR", "JPY", "GBP"}

HEAVYWEIGHTS = {
    "NIFTY": ["HDFCBANK", "RELIANCE", "ICICIBANK", "INFY", "TCS", "BHARTIARTL"],
    "BANKNIFTY": ["HDFCBANK", "ICICIBANK", "SBIN", "KOTAKBANK", "AXISBANK"],
}

# Market headlines (public RSS feeds): Indian market news plus a world-news search
HEADLINE_FEEDS = [
    ("Economic Times", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms"),
    ("Moneycontrol", "https://www.moneycontrol.com/rss/marketreports.xml"),
    ("Google News", "https://news.google.com/rss/search?q=stock+market+OR+Fed+OR+RBI+OR+tariffs+OR+Trump+OR+crude+oil"
                    "+when:1d&hl=en-IN&gl=IN&ceid=IN:en"),
]

# Words that usually mean a headline can move Indian indices
IMPORTANT_WORDS = {
    3: ["fed ", "federal reserve", "powell", "rbi", "repo rate", "rate cut", "rate hike", "tariff", "trump",
        "war", "sanction", "recession", "budget", "crash", "sell-off", "selloff"],
    2: ["inflation", "cpi", "gdp", "fii", "fpi", "crude", "oil price", "rupee", "dollar", "china", "bond yield",
        "jobs report", "payroll", "sebi", "opec", "geopolitic", "missile", "election"],
    1: ["nifty", "sensex", "bank nifty", "banknifty", "hdfc bank", "icici bank", "sbi", "reliance", "infosys",
        "earnings", "results", "q3", "q4", "rally", "slump", "record high"],
}

# Calendar events that matter here: high impact from the US or China, and any central-bank decision
KEY_CURRENCIES = {"USD", "CNY"}
CENTRAL_BANK_WORDS = ("rate", "monetary policy", "fomc", "press conference", "policy statement")

EVENT_BEFORE_MIN = 15
EVENT_AFTER_MIN = 10


# ============================================================
# Fetching with a small disk cache
# ============================================================

_FAILED = {}          # name -> (time, error); wait 10 min before trying a failed source again
RETRY_AFTER_S = 600


def _cached(name, max_age_s, fetch):
    """Return (data, error, fetched_at). Uses the disk copy while fresh; on failure falls back to it."""
    CACHE_DIR.mkdir(exist_ok=True)
    path = CACHE_DIR / f"{name}.json"
    old = None
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            old = None
    if old and time.time() - old.get("at", 0) < max_age_s:
        return old["data"], None, old["at"]

    failed = _FAILED.get(name)
    if failed and time.time() - failed[0] < RETRY_AFTER_S:
        exc = failed[1]
        if old:
            return old["data"], f"{exc} (showing the copy from {_ago(old['at'])})", old["at"]
        return None, exc, None

    try:
        data = fetch()
        path.write_text(json.dumps({"at": time.time(), "data": data}), encoding="utf-8")
        _FAILED.pop(name, None)
        return data, None, time.time()
    except Exception as exc:
        msg = str(exc)
        msg = "couldn't connect" if "Max retries" in msg or "Connection" in msg else msg[:160]
        exc = msg
        _FAILED[name] = (time.time(), msg)
        if old:
            return old["data"], f"{exc} (showing the copy from {_ago(old['at'])})", old["at"]
        return None, str(exc), None


def _ago(ts):
    mins = int((time.time() - ts) // 60)
    return f"{mins} min ago" if mins < 120 else f"{mins // 60} h ago"


def _fetch_ff():
    import requests
    r = requests.get(FF_URL, headers=UA, timeout=(3, 8))
    if r.status_code == 429:
        raise RuntimeError("Forex Factory says too many requests; trying again later")
    r.raise_for_status()
    return r.json()


def _nse_session():
    import requests
    s = requests.Session()
    s.headers.update(UA)
    s.headers["Referer"] = NSE_HOME + "/"
    s.get(NSE_HOME, timeout=(3, 5))       # sets the cookies NSE's API wants
    return s


def _fetch_nse(symbol_key):
    s = _nse_session()
    out = {"holidays": [], "announcements": []}

    r = s.get(NSE_HOLIDAYS, timeout=(3, 5))
    r.raise_for_status()
    out["holidays"] = [
        {"date": h.get("tradingDate"), "name": h.get("description")}
        for h in (r.json().get("FO") or r.json().get("CM") or [])
    ]

    for sym in HEAVYWEIGHTS.get(symbol_key, []):
        try:
            r = s.get(NSE_ANNOUNCEMENTS.format(sym=sym), timeout=(3, 5))
            r.raise_for_status()
            for a in (r.json() or [])[:3]:
                out["announcements"].append({
                    "symbol": a.get("symbol") or sym,
                    "subject": a.get("desc") or a.get("attchmntText") or "",
                    "detail": (a.get("attchmntText") or "")[:300],
                    "time": a.get("an_dt") or a.get("sort_date"),
                })
        except Exception:
            continue
    return out


def _fetch_headlines():
    import email.utils
    import xml.etree.ElementTree as ET

    import requests

    items, errors = [], []
    for source, url in HEADLINE_FEEDS:
        try:
            r = requests.get(url, headers=UA, timeout=(3, 8))
            r.raise_for_status()
            root = ET.fromstring(r.content)
            for it in root.iter("item"):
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


def _importance(title):
    t = f" {title.lower()} "
    return sum(w for w, words in IMPORTANT_WORDS.items() for k in words if k in t)


def headlines(raw, now, limit=30):
    """Last 24 h, newest first, duplicates removed, each with an importance score."""
    seen, out = set(), []
    cutoff = now.timestamp() - 24 * 3600
    for h in sorted(raw or [], key=lambda h: h.get("ts") or 0, reverse=True):
        key = h["title"].lower()[:70]
        if key in seen or (h.get("ts") and h["ts"] < cutoff):
            continue
        seen.add(key)
        t = datetime.fromtimestamp(h["ts"], IST) if h.get("ts") else None
        out.append({**h, "time": t, "score": _importance(h["title"])})
    return out[:limit]


def is_key_event(e):
    """High impact from the US or China, or any central-bank rate decision."""
    title = (e.get("title") or "").lower()
    return e["impact"] == "High" and (
        e["currency"] in KEY_CURRENCIES or any(w in title for w in CENTRAL_BANK_WORDS)
    )


# ============================================================
# Shaping
# ============================================================

def _parse_time(value):
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone(timedelta(hours=-5)))   # the feed is in New York time
    return t.astimezone(IST)


def economic_events(raw, now):
    """High/medium impact events for the currencies that matter, from yesterday on, in IST."""
    out = []
    for e in raw or []:
        if e.get("country") not in CURRENCIES or e.get("impact") not in ("High", "Medium"):
            continue
        t = _parse_time(e.get("date"))
        if not t or t < now - timedelta(days=1):
            continue
        out.append({
            "time": t, "currency": e.get("country"), "title": e.get("title"), "impact": e.get("impact"),
            "forecast": e.get("forecast") or None, "previous": e.get("previous") or None,
            "actual": e.get("actual") or None,
        })
    return sorted(out, key=lambda e: e["time"])


def _next_trading_day(day, holidays):
    off = {h["date_obj"] for h in holidays if h.get("date_obj")}
    d = day + timedelta(days=1)
    while d.weekday() >= 5 or d in off:
        d += timedelta(days=1)
    return d


def _holiday_dates(holidays):
    out = []
    for h in holidays or []:
        try:
            out.append({**h, "date_obj": datetime.strptime(h["date"], "%d-%b-%Y").date()})
        except Exception:
            continue
    return out


def load(symbol_key, now=None):
    """Everything the page, the rules and the AI need. Never raises."""
    now = (now or datetime.now(IST))
    if now.tzinfo is None:
        now = now.replace(tzinfo=IST)

    ff, ff_err, ff_at = _cached("ff_calendar", 3600, _fetch_ff)
    hl, hl_err, hl_at = _cached("headlines", 900, _fetch_headlines)
    nse, nse_err, nse_at = _cached(f"nse_{symbol_key}", 1800, lambda: _fetch_nse(symbol_key))

    events = economic_events(ff, now)
    holidays = _holiday_dates((nse or {}).get("holidays"))
    upcoming_holidays = [h for h in holidays if h["date_obj"] >= now.date()][:3]

    return {
        "now": now,
        "events": events,
        "events_error": ff_err,
        "events_at": ff_at,
        "holidays": upcoming_holidays,
        "next_trading_day": _next_trading_day(now.date(), holidays) if holidays else None,
        "announcements": (nse or {}).get("announcements") or [],
        "nse_error": nse_err,
        "nse_at": nse_at,
        "headlines": headlines(hl, now),
        "headlines_error": hl_err,
    }


# ============================================================
# Rules that use the events
# ============================================================

def event_risk(news, now):
    """The high-impact event inside the no-trade window around now, or None."""
    for e in (news or {}).get("events") or []:
        if e["impact"] != "High":
            continue
        mins = (e["time"] - now).total_seconds() / 60
        if -EVENT_AFTER_MIN <= mins <= EVENT_BEFORE_MIN:
            return {**e, "minutes": mins}
    return None


def overnight_events(news, now):
    """High-impact events between today's close and the next open."""
    close = now.replace(hour=15, minute=30, second=0, microsecond=0)
    nxt = news.get("next_trading_day") or (now.date() + timedelta(days=1 if now.weekday() < 4 else 7 - now.weekday()))
    reopen = datetime(nxt.year, nxt.month, nxt.day, 9, 15, tzinfo=IST)
    return [e for e in news.get("events") or [] if e["impact"] == "High" and close <= e["time"] < reopen]


def apply_to_signals(styles, news, now, real_clock):
    """Adjust the style reads in place for scheduled events (real data only)."""
    if not news or not real_clock:
        return
    now = now if now.tzinfo else now.replace(tzinfo=IST)

    risk = event_risk(news, now)
    if risk:
        when = (f"in {risk['minutes']:.0f} min" if risk["minutes"] > 0 else f"{-risk['minutes']:.0f} min ago")
        msg = (f"High-impact event: {risk['currency']} {risk['title']} at {risk['time']:%H:%M} IST ({when}). "
               "Prices can jump either way around it.")
        for key in ("scalp", "swing30", "forecast"):
            rec = styles.get(key)
            if rec and rec.get("action") in ("BUY_CALL", "BUY_PUT"):
                rec["action"] = "NO_TRADE"
                rec["confidence"] = "NONE"
            if rec is not None:
                rec.setdefault("blockers", []).insert(0, msg)

    btst = styles.get("btst")
    if btst is not None:
        overnight = overnight_events(news, now)
        if overnight:
            names = ", ".join(f"{e['currency']} {e['title']} ({e['time']:%a %H:%M})" for e in overnight[:3])
            btst.setdefault("warnings", []).insert(0, f"High-impact events before the next open: {names}. Gaps can be bigger.")
        nxt = news.get("next_trading_day")
        if nxt and (nxt - now.date()).days > 1 and now.weekday() < 4:
            btst.setdefault("warnings", []).insert(
                0, f"Next trading day is {nxt:%a %d %b} (market holiday in between): more time decay and gap risk."
            )


def for_ai(news, limit=12):
    """Compact news context for the chat / AI brief."""
    if not news:
        return None
    return {
        "events": [
            {"time_ist": f"{e['time']:%a %d %b %H:%M}", "currency": e["currency"], "event": e["title"],
             "impact": e["impact"], "forecast": e["forecast"], "previous": e["previous"], "actual": e["actual"]}
            for e in news["events"]
            if e["time"] >= news["now"] - timedelta(hours=18)
        ][:limit],
        "nse_holidays": [f"{h['date']} {h['name']}" for h in news.get("holidays") or []],
        "headlines": [
            {"time_ist": f"{h['time']:%a %H:%M}" if h.get("time") else None, "source": h["source"], "title": h["title"]}
            for h in news.get("headlines") or []
        ][:25],
        "company_announcements": [
            {"symbol": a["symbol"], "subject": a["subject"], "time": a["time"]} for a in news.get("announcements") or []
        ][:limit],
        "rules": f"No new scalp/30-min trades from {EVENT_BEFORE_MIN} min before to {EVENT_AFTER_MIN} min after a "
                 "high-impact event; BTST warns about overnight events and holidays.",
    }
