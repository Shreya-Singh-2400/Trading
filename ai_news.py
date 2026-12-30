"""
Headlines read by the AI (Claude or OpenAI, whichever key is in .env), in place of keyword matching.

For each fresh headline the AI answers, as JSON:
  about     which F&O stocks / commodities it is really about (symbols), [] if none
  dir       "up" / "down" / "none": the likely effect on those prices
  reason    true if it gives a cause for a move (results, orders, approvals, ratings, regulators,
            deals, management, supply, war...), false if it only reports the price
  strength  0-3: how much it should move the price
  priced_in true if it's old news the market has most likely traded already
  why       a few words

Each headline is read once (cached in .cache/ai_news.json) in a background thread, so the page never
waits; until a headline is read, or if no AI key is set, the keyword reading is used.

Every label is also logged to history/ai_news_log.csv. The stock model (stock_model.py) learns from
that log: once there are enough days of it, the AI's pre-open reading of each stock's news becomes a
model feature, and the walk-forward test reports whether it actually helps and how often the AI's
direction was right.
"""

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / ".cache" / "ai_news.json"
LOG = ROOT / "history" / "ai_news_log.csv"
BATCH = 30
_LOCK = threading.Lock()
_STATE = {"labels": None, "busy": False, "error": None, "last_call": 0.0}


def available():
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("OPENAI_API_KEY"))


def _key(title):
    return hashlib.sha1(title.strip().lower().encode()).hexdigest()[:16]


def _load():
    if _STATE["labels"] is None:
        try:
            _STATE["labels"] = json.loads(CACHE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _STATE["labels"] = {}
    return _STATE["labels"]


def _save():
    try:
        CACHE.parent.mkdir(exist_ok=True)
        CACHE.write_text(json.dumps(_STATE["labels"]), encoding="utf-8")
    except OSError:
        pass


SYSTEM = """You read market headlines for an Indian intraday trader and label each one.
Universe ({kind}): {universe}

For every headline, return one JSON object per line (JSON Lines, nothing else):
{{"i": <number>, "about": [<symbols from the universe it is really about>], "dir": "up"|"down"|"none", "reason": true|false, "strength": 0-3, "priced_in": true|false, "scope": "company"|"sector"|"market", "why": "<max 12 words>"}}

Rules:
- "about": symbols from the universe above that the headline names or is clearly about (a roundup that lists price moves is about the companies it names; mark it reason=false). Leave out companies that only share a word with the headline. [] if none.
- "dir": the likely effect on the price of those symbols today. For commodities think it through (e.g. Middle East supply risk -> crude up; a ceasefire -> crude down; a stronger dollar -> gold down).
- "reason": true only if the headline gives a cause (results, guidance, orders, approvals or regulator action, rating or target changes, deals, stake sales, management changes, supply or demand news, policy). false if it only reports that the price moved ("shares fall 2%", "top gainers", "stocks to watch").
- "strength": 0 none, 1 small, 2 clear, 3 big (e.g. a large order vs company size, a regulator ban, a major war event).
- "priced_in": true if it is old news or the move it describes has already happened.
- "scope": "company" if it is about these companies' own news (their results, orders, deals, ratings, a
  regulator acting on them, their own share move). "sector" if it is about a whole industry or group
  (banks, PSU banks, IT, pharma, metals, autos) and only names companies as examples of the group.
  "market" if it is about the whole market (Sensex / Nifty moves, overall FII flows, the rupee, "why is the
  market down today"). For commodities use "company" for news about that commodity itself.
Be strict: when unsure, use "none" and strength 0."""


def _ask(items, kind, universe):
    import llm
    lines = "\n".join(f"{i}. {t}" for i, t in enumerate(items))
    text = llm.chat(SYSTEM.format(kind=kind, universe=universe), [{"role": "user", "content": lines}], max_tokens=3000)
    out = {}
    for ln in text.splitlines():
        ln = ln.strip().strip(",")
        if not ln.startswith("{"):
            continue
        try:
            d = json.loads(ln)
            i = int(d["i"])
        except (ValueError, KeyError, TypeError):
            continue
        if 0 <= i < len(items):
            out[items[i]] = {
                "about": [str(a).upper() for a in d.get("about") or []],
                "dir": d.get("dir") if d.get("dir") in ("up", "down") else "none",
                "reason": bool(d.get("reason")),
                "strength": max(0, min(3, int(d.get("strength") or 0))),
                "priced_in": bool(d.get("priced_in")),
                "scope": d.get("scope") if d.get("scope") in ("company", "sector", "market") else "company",
                "why": str(d.get("why") or "")[:100],
            }
    return out


def _log(rows):
    import csv
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        new = not LOG.exists()
        with LOG.open("a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["labelled_at", "published", "symbol", "dir", "strength", "reason", "priced_in", "title"])
            for title, ts, lab in rows:
                for sym in lab["about"] or [""]:
                    w.writerow([int(time.time()), int(ts or 0), sym, lab["dir"], lab["strength"], int(lab["reason"]),
                                int(lab["priced_in"]), title[:200]])
    except OSError:
        pass


def _work(todo, kind, universe):
    try:
        for i in range(0, len(todo), BATCH):
            part = todo[i:i + BATCH]
            got = _ask([t for t, _ in part], kind, universe)
            with _LOCK:
                labels = _load()
                for t, ts in part:
                    labels[_key(t)] = got.get(t) or {"about": [], "dir": "none", "reason": False, "strength": 0,
                                                     "priced_in": False, "why": "", "unread": True}
                _save()
            _log([(t, ts, got[t]) for t, ts in part if t in got])
        _STATE["error"] = None
    except Exception as exc:
        _STATE["error"] = str(exc)[:160]
    finally:
        _STATE["busy"] = False
        _STATE["last_call"] = time.time()


def labels(heads, kind, universe):
    """{title: label} for the headlines the AI has read; starts a background read of new ones."""
    if not available():
        return {}
    with _LOCK:
        have = _load()
        out = {h["title"]: have[_key(h["title"])] for h in heads if _key(h["title"]) in have
               and not have[_key(h["title"])].get("unread")}
        # stock headlines read before "scope" existed are read again (in the background; the old reading is
        # used meanwhile)
        todo = [(h["title"], h.get("ts")) for h in heads if _key(h["title"]) not in have
                or (kind.startswith("NSE") and "scope" not in have[_key(h["title"])] and not have[_key(h["title"])].get("unread"))]
        retry_ok = time.time() - _STATE["last_call"] > (300 if _STATE["error"] else 20)
        if todo and not _STATE["busy"] and retry_ok:
            _STATE["busy"] = True
            threading.Thread(target=_work, args=(todo[:120], kind, universe), daemon=True).start()
    return out


def status():
    """One line for the page."""
    if not available():
        return "News read by keywords (add an AI key to .env for AI reading)."
    if _STATE["error"]:
        return f"AI news reading failed just now ({_STATE['error'][:80]}); keywords used meanwhile."
    import config
    who = "Claude" if os.getenv("ANTHROPIC_API_KEY") else "OpenAI"
    model = config.ANTHROPIC_MODEL if who == "Claude" else config.LLM_MODEL
    return f"News read by AI ({who}, {model}){'; reading new headlines…' if _STATE['busy'] else ''}."


def apply(hit, lab, symbol):
    """A headline hit for one symbol, with the AI's reading in place of the keywords.
    None if the AI says the headline isn't about this symbol."""
    if not lab:
        return hit
    if lab["about"] and symbol.upper() not in lab["about"]:
        return None
    if not lab["about"]:
        return None
    tone = {"up": 1, "down": -1}.get(lab["dir"], 0)
    return dict(hit, tone=tone, kind="cause" if lab["reason"] else "report", ai=lab,
                ai_priced_in=lab["priced_in"])


# ---------- for the stock model: the AI's pre-open reading per stock and day ----------

def daily_features(sessions):
    """DataFrame [date, symbol, ai_news, ai_n]: signed strength of headlines with a reason (not priced in)
    published after the previous session's close and before that day's open. `sessions`: sorted dates."""
    import pandas as pd
    if not LOG.exists():
        return pd.DataFrame(columns=["date", "symbol", "ai_news", "ai_n"])
    d = pd.read_csv(LOG)
    d = d[(d["symbol"].astype(str).str.len() > 0) & (d["reason"] == 1) & (d["priced_in"] == 0) & (d["published"] > 0)]
    if d.empty:
        return pd.DataFrame(columns=["date", "symbol", "ai_news", "ai_n"])
    ts = pd.to_datetime(d["published"], unit="s", utc=True).dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    sess = pd.Series(pd.to_datetime(sorted(sessions)))
    # the session a headline affects at the open: the first session whose 09:15 is after it
    opens = sess + pd.Timedelta(hours=9, minutes=15)
    idx = opens.searchsorted(ts)
    ok = idx < len(sess)
    d = d[ok.values if hasattr(ok, "values") else ok].copy()
    d["date"] = sess.iloc[idx[ok]].values
    d["signed"] = d["strength"] * d["dir"].map({"up": 1, "down": -1}).fillna(0)
    g = d.groupby(["date", "symbol"]).agg(ai_news=("signed", "sum"), ai_n=("signed", "size")).reset_index()
    return g
