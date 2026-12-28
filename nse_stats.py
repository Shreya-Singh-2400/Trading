"""
NSE's own "Market Statistics" (nseindia.com home page): stocks traded, advances, declines,
unchanged, stocks at 52-week high / low, and stocks in upper / lower circuit, for ALL stocks
traded on NSE today.

Read from NSE's public JSON (the same data its Live Analysis pages use), at most once a minute.
NSE sometimes refuses requests that don't come from a browser; then this returns None, waits
5 minutes before trying again, and the dashboard shows the Nifty 500 count instead.
"""
import time

HOME = "https://www.nseindia.com"
URLS = {
    "advance": HOME + "/api/live-analysis-advance",
    "band": HOME + "/api/live-analysis-price-band-hitter",
    "high52": HOME + "/api/live-analysis-data-52weekhighstock",
    "low52": HOME + "/api/live-analysis-data-52weeklowstock",
}
_CACHE = {"at": 0, "data": None, "failed_at": 0}
_SESSION = {"s": None, "at": 0}


def _session():
    import requests
    if _SESSION["s"] is None or time.time() - _SESSION["at"] > 600:
        s = requests.Session()
        s.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                          "Chrome/124.0 Safari/537.36",
            "Accept": "application/json, text/plain, */*", "Accept-Language": "en-IN,en;q=0.9",
            "Referer": HOME + "/market-data/live-market-indices",
        })
        s.get(HOME, timeout=(3, 5))          # cookies NSE's API wants
        _SESSION.update(s=s, at=time.time())
    return _SESSION["s"]


def _find_counts(obj):
    """Find {'advances': .., 'declines': .., 'unchanged': .., 'total': ..} anywhere in NSE's JSON."""
    if isinstance(obj, dict):
        low = {str(k).lower(): v for k, v in obj.items()}
        adv = next((low[k] for k in ("advances", "advance") if k in low and not isinstance(low[k], (dict, list))), None)
        dec = next((low[k] for k in ("declines", "decline") if k in low and not isinstance(low[k], (dict, list))), None)
        if adv is not None and dec is not None:
            unch = next((low[k] for k in ("unchanged", "unchange") if k in low), 0)
            total = low.get("total")
            return {"advances": int(adv), "declines": int(dec), "unchanged": int(unch or 0),
                    "total": int(total) if total not in (None, "") else None}
        for v in obj.values():
            got = _find_counts(v)
            if got:
                return got
    elif isinstance(obj, list):
        for v in obj:
            got = _find_counts(v)
            if got:
                return got
    return None


def _count_list(obj, *path):
    """Length of the stock list at obj[path...]['data'] (or a 'count'), or None."""
    cur = obj
    for p in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(p) or cur.get(p.lower()) or cur.get(p.capitalize())
    if isinstance(cur, dict):
        if isinstance(cur.get("count"), (int, float)):
            return int(cur["count"])
        cur = cur.get("data")
    return len(cur) if isinstance(cur, list) else None


def read():
    """NSE market statistics as a dict (same keys the dashboard uses for breadth), or None."""
    now = time.time()
    if _CACHE["data"] and now - _CACHE["at"] < 60:
        return _CACHE["data"]
    if now - _CACHE["failed_at"] < 300:
        return _CACHE["data"]
    try:
        s = _session()
        r = s.get(URLS["advance"], timeout=(3, 5))
        r.raise_for_status()
        c = _find_counts(r.json())
        if not c:
            raise ValueError("no advances / declines in NSE's reply")
        out = {"up": c["advances"], "down": c["declines"], "flat": c["unchanged"],
               "n": c["total"] or (c["advances"] + c["declines"] + c["unchanged"]),
               "source": "NSE, all traded stocks"}
        out["up_pct"] = round(out["up"] / max(out["n"], 1) * 100)
        out["ad_ratio"] = round(out["up"] / max(out["down"], 1), 2)
        for key, name, path in (("upper", "band", ("upper", "AllSec")), ("lower", "band", ("lower", "AllSec")),
                                ("high52", "high52", ()), ("low52", "low52", ())):
            try:
                if name == "band":
                    j = out.setdefault("_band", None) or s.get(URLS["band"], timeout=(3, 5)).json()
                    out["_band"] = j
                else:
                    j = s.get(URLS[name], timeout=(3, 5)).json()
                n = _count_list(j, *path) if path else (
                    _count_list(j) if isinstance(j, dict) and "data" in j else len(j) if isinstance(j, list) else None)
                if n is not None:
                    out[key] = n
            except Exception:
                pass
        out.pop("_band", None)
        _CACHE.update(at=now, data=out)
        return out
    except Exception:
        _CACHE["failed_at"] = now
        _SESSION["s"] = None
        return _CACHE["data"]
