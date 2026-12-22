"""
Market movers and breadth for the index you're looking at.

  movers  = the index's own stocks sorted by % change today (top gainers / losers)
  breadth = how many of them are up vs down. When the index rises but most of its
            stocks fall (or the other way round), the move is carried by a few
            heavyweights and often doesn't last: a warning sign for a new trade.

Constituents come from NSE Indices' official list (refreshed weekly, cached), with the
built-in lists below as a fallback. Yesterday's closes are read from Groww once a day.
"""
import io
import json
import time
from datetime import date
from pathlib import Path

CACHE = Path(__file__).with_name(".cache")

# Fallback lists (NSE Indices, as of December 2026: Nifty 50 after the 30 Sep 2026 review, BSE in for Wipro)
FALLBACK = {
    "NIFTY": [
        "ADANIENT", "ADANIPORTS", "APOLLOHOSP", "ASIANPAINT", "AXISBANK", "BAJAJ-AUTO", "BAJFINANCE",
        "BAJAJFINSV", "BEL", "BHARTIARTL", "BSE", "CIPLA", "COALINDIA", "DRREDDY", "EICHERMOT", "ETERNAL",
        "GRASIM", "HCLTECH", "HDFCBANK", "HDFCLIFE", "HINDALCO", "HINDUNILVR", "ICICIBANK", "INDIGO", "INFY",
        "ITC", "JIOFIN", "JSWSTEEL", "KOTAKBANK", "LT", "M&M", "MARUTI", "MAXHEALTH", "NESTLEIND", "NTPC",
        "ONGC", "POWERGRID", "RELIANCE", "SBILIFE", "SBIN", "SHRIRAMFIN", "SUNPHARMA", "TATACONSUM", "TMPV",
        "TATASTEEL", "TCS", "TECHM", "TITAN", "TRENT", "ULTRACEMCO",
    ],
    "BANKNIFTY": [
        "HDFCBANK", "ICICIBANK", "SBIN", "AXISBANK", "KOTAKBANK", "INDUSINDBK", "FEDERALBNK", "IDFCFIRSTB",
        "AUBANK", "BANKBARODA", "PNB", "CANBK", "UNIONBANK", "YESBANK",
    ],
}
LIST_URL = {
    "NIFTY": "https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv",
    "BANKNIFTY": "https://www.niftyindices.com/IndexConstituent/ind_niftybanklist.csv",
    "NIFTY500": "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv",
}
# Whole-market breadth uses the Nifty 500 (about 90% of NSE's value). Its yesterday's closes are
# filled in a little at a time so they never crowd out the live position checks.
BROAD_CLOSES_PER_READ = 60
WEAK, STRONG = 40, 60     # % of stocks up: below 40% is weak breadth, above 60% strong


def _read_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _write_json(path, data):
    try:
        CACHE.mkdir(exist_ok=True)
        path.write_text(json.dumps(data))
    except OSError:
        pass


def constituents(symbol):
    """The index's stock symbols: NSE Indices' file (cached a week), else the built-in list."""
    path = CACHE / f"constituents_{symbol}.json"
    hit = _read_json(path)
    # NSE Indices list: keep a week. Built-in list after a failed download: try again the next day.
    keep = 7 * 86400 if hit and hit.get("source") == "NSE Indices" else 86400
    if hit and time.time() - hit.get("at", 0) < keep and hit.get("symbols"):
        return hit["symbols"], hit.get("source", "NSE Indices")
    try:
        import pandas as pd
        import requests
        r = requests.get(LIST_URL[symbol], timeout=8, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        syms = [str(s).strip() for s in pd.read_csv(io.StringIO(r.text))["Symbol"] if str(s).strip()]
        if len(syms) >= {"NIFTY": 40, "BANKNIFTY": 10, "NIFTY500": 400}.get(symbol, 10):
            _write_json(path, {"at": time.time(), "symbols": syms, "source": "NSE Indices"})
            return syms, "NSE Indices"
    except Exception:
        pass
    if symbol not in FALLBACK:
        return [], None
    _write_json(path, {"at": time.time(), "symbols": FALLBACK[symbol], "source": "built-in list (Dec 2026)"})
    return FALLBACK[symbol], "built-in list (Dec 2026)"


def prev_closes(provider, symbols, today=None, limit=None):
    """Yesterday's close per stock, read from Groww once a day and cached (at most `limit` new ones per call)."""
    today = str(today or date.today())
    path = CACHE / f"prevclose_{today}.json"
    have = _read_json(path) or {}
    missing = [s for s in symbols if s not in have][:limit]
    if missing:
        for s in missing:
            try:
                c = provider.get_prev_close(s, today)
                if c:
                    have[s] = c
            except Exception:
                pass
        _write_json(path, have)
    return have


def today_opens(provider, symbols, today=None, limit=None):
    """Today's opening price per stock (= the pre-open price), read once after 09:15 and cached."""
    today = str(today or date.today())
    path = CACHE / f"open_{today}.json"
    have = _read_json(path) or {}
    missing = [s for s in symbols if s not in have][:limit]
    if missing:
        for s in missing:
            try:
                o = provider.get_today_open(s, today)
                if o:
                    have[s] = o
            except Exception:
                pass
        _write_json(path, have)
    return have


def opening_breadth(provider, symbol, today=None):
    """
    Advances / declines at the open for the index's stocks: each stock's opening price (which the
    pre-open session sets) against yesterday's close. Matches NSE's pre-open Advances / Declines.
    """
    syms, _ = constituents(symbol)
    prev = prev_closes(provider, syms, today)
    opens = today_opens(provider, syms, today, limit=30)
    both = [(opens[s], prev[s]) for s in syms if s in opens and s in prev and prev[s]]
    if len(both) < 0.9 * len(syms):
        return None
    up = sum(o > c for o, c in both)
    down = sum(o < c for o, c in both)
    return {"advances": up, "declines": down, "unchanged": len(both) - up - down,
            "source": "Groww, each stock's open vs yesterday's close"}


def read(provider, symbol, today=None):
    """Gainers, losers and breadth for the index's stocks, or None if prices aren't available."""
    syms, source = constituents(symbol)
    try:
        ltp = provider.get_stock_ltps(syms) or {}
    except Exception:
        ltp = {}
    if not ltp:
        return None
    prev = prev_closes(provider, syms, today)
    rows = []
    for s in syms:
        p, c = ltp.get(s), prev.get(s)
        if isinstance(p, (int, float)) and isinstance(c, (int, float)) and c > 0:
            rows.append({"symbol": s, "ltp": p, "chg_pct": round((p / c - 1) * 100, 2)})
    if len(rows) < max(5, len(syms) // 2):
        return None
    rows.sort(key=lambda r: r["chg_pct"], reverse=True)
    up = sum(r["chg_pct"] > 0.05 for r in rows)
    down = sum(r["chg_pct"] < -0.05 for r in rows)
    return {
        "n": len(rows), "of": len(syms), "up": up, "down": down, "flat": len(rows) - up - down,
        "up_pct": round(up / len(rows) * 100),
        "gainers": [r for r in rows[:5] if r["chg_pct"] > 0],
        "losers": [r for r in rows[::-1][:5] if r["chg_pct"] < 0],
        "source": source,
    }


def broad(provider, today=None):
    """
    Whole-market advances / declines over the Nifty 500 (like NSE's Advances / Declines boxes,
    which count every traded stock). Returns None until enough closes are cached (a few minutes
    after the first start of the day).
    """
    syms, source = constituents("NIFTY500")
    if not syms:
        return None
    prev = prev_closes(provider, syms, today, limit=BROAD_CLOSES_PER_READ)
    ready = [s for s in syms if s in prev]
    if len(ready) < 0.8 * len(syms):
        return {"loading": True, "have": len(ready), "of": len(syms)}
    try:
        ltp = provider.get_stock_ltps(ready) or {}
    except Exception:
        return None
    chg = [(ltp[s] / prev[s] - 1) * 100 for s in ready if s in ltp and prev[s]]
    if len(chg) < 0.8 * len(syms):
        return None
    up = sum(c > 0.05 for c in chg)
    down = sum(c < -0.05 for c in chg)
    return {"n": len(chg), "up": up, "down": down, "flat": len(chg) - up - down,
            "up_pct": round(up / len(chg) * 100), "ad_ratio": round(up / max(down, 1), 2)}


def breadth_note(m):
    """One line describing breadth."""
    if not m:
        return None
    word = "weak" if m["up_pct"] < WEAK else "strong" if m["up_pct"] > STRONG else "mixed"
    return f"Breadth {word}: {m['up']} up, {m['down']} down of {m['n']} stocks."


def check_broad(rec, b):
    """Whole-market breadth against a suggested trade (context, softer than the index's own stocks)."""
    if not b or b.get("loading") or rec.get("action") not in ("BUY_CALL", "BUY_PUT"):
        return
    if rec["action"] == "BUY_CALL" and b["up_pct"] < 30:
        rec.setdefault("warnings", []).append(
            f"Whole market is weak: only {b['up']} of {b['n']} Nifty 500 stocks are up ({b['down']} down).")
    elif rec["action"] == "BUY_PUT" and b["up_pct"] > 70:
        rec.setdefault("warnings", []).append(
            f"Whole market is strong: {b['up']} of {b['n']} Nifty 500 stocks are up ({b['down']} down).")


def check(rec, m, index_chg_pct=None):
    """
    Warn when a suggested trade goes against breadth:
      BUY CALL while most stocks are falling, or BUY PUT while most are rising.
    """
    if not m or rec.get("action") not in ("BUY_CALL", "BUY_PUT"):
        return
    move = ""
    if isinstance(index_chg_pct, (int, float)):
        move = f"the index is {'up' if index_chg_pct >= 0 else 'down'} {abs(index_chg_pct):.2f}% but "
    if rec["action"] == "BUY_CALL" and m["up_pct"] < WEAK:
        rec.setdefault("warnings", []).append(
            f"Weak breadth: {move}only {m['up']} of {m['n']} stocks are up. A rise carried by a few "
            "heavyweights often fades; consider a smaller size or waiting.")
    elif rec["action"] == "BUY_PUT" and m["up_pct"] > STRONG:
        rec.setdefault("warnings", []).append(
            f"Strong breadth: {move}{m['up']} of {m['n']} stocks are up. A fall carried by a few "
            "heavyweights often fades; consider a smaller size or waiting.")
    elif (rec["action"] == "BUY_CALL" and m["up_pct"] > STRONG) or (rec["action"] == "BUY_PUT" and m["up_pct"] < WEAK):
        rec.setdefault("reasons", []).append(f"Breadth agrees: {m['up']} up, {m['down']} down of {m['n']} stocks.")
