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
}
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
        if len(syms) >= (40 if symbol == "NIFTY" else 10):
            _write_json(path, {"at": time.time(), "symbols": syms, "source": "NSE Indices"})
            return syms, "NSE Indices"
    except Exception:
        pass
    _write_json(path, {"at": time.time(), "symbols": FALLBACK[symbol], "source": "built-in list (Dec 2026)"})
    return FALLBACK[symbol], "built-in list (Dec 2026)"


def prev_closes(provider, symbols, today=None):
    """Yesterday's close per stock, read from Groww once a day and cached."""
    today = str(today or date.today())
    path = CACHE / f"prevclose_{today}.json"
    have = _read_json(path) or {}
    missing = [s for s in symbols if s not in have]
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


def breadth_note(m):
    """One line describing breadth."""
    if not m:
        return None
    word = "weak" if m["up_pct"] < WEAK else "strong" if m["up_pct"] > STRONG else "mixed"
    return f"Breadth {word}: {m['up']} up, {m['down']} down of {m['n']} stocks."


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
