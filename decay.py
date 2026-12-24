"""
Time decay for options you hold close to expiry.

An option far from its strike loses value every day just from time passing, and over a holiday
or a weekend several days pass with no session to recover in. This works out:
  - trading sessions left to expiry (weekdays, minus NSE holidays from the cached NSE list, or a
    small built-in list when that isn't available)
  - the next session's date, and how many calendar days away it is
  - the premium the option would be worth at the next open if the underlying doesn't move
    (Black-Scholes at today's implied volatility, with less time left)
"""

import json
import math
from datetime import date, datetime, timedelta
from pathlib import Path

CACHE = Path(__file__).resolve().parent / ".cache"
KNOWN = {"2026-12-25", "2027-01-26", "2027-03-22", "2027-08-15", "2027-10-02"}   # fallback only


def holidays():
    out = set(KNOWN)
    for p in CACHE.glob("nse_*.json"):
        # other NSE caches (company filings...) share the prefix and hold lists: skip anything that isn't
        # the holiday list
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            data = raw.get("data") if isinstance(raw, dict) else None
            hols = data.get("holidays") if isinstance(data, dict) else None
            for h in hols if isinstance(hols, list) else []:
                try:
                    out.add(datetime.strptime(str(h.get("date")), "%d-%b-%Y").date().isoformat())
                except (ValueError, AttributeError):
                    continue
        except Exception:
            continue
    return out


def is_session(d, hol=None):
    hol = hol if hol is not None else holidays()
    return d.weekday() < 5 and d.isoformat() not in hol


def next_session(today):
    hol = holidays()
    d = today + timedelta(days=1)
    while not is_session(d, hol):
        d += timedelta(days=1)
    return d


def sessions_left(today, expiry):
    """Sessions from today (included, if it is one) to expiry (included)."""
    hol = holidays()
    n, d = 0, today
    while d <= expiry:
        n += is_session(d, hol)
        d += timedelta(days=1)
    return n


def _bs(sp, k, t, sig, typ, r=0.065):
    nc = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))
    d1 = (math.log(sp / k) + (r + sig * sig / 2) * t) / (sig * math.sqrt(t))
    d2 = d1 - sig * math.sqrt(t)
    if typ == "CE":
        return sp * nc(d1) - k * math.exp(-r * t) * nc(d2)
    return k * math.exp(-r * t) * nc(-d2) - sp * nc(-d1)


def overnight(prem, spot, strike, expiry, typ, now, close_hm=(15, 30)):
    """What holding to the next session costs if the underlying stays put.
    {'next': date, 'gap_days', 'sessions_left', 'value_next', 'loss_pct', 'holiday': bool} or None."""
    try:
        exp = expiry if isinstance(expiry, date) else datetime.strptime(str(expiry)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None
    if not all(isinstance(x, (int, float)) and x > 0 for x in (prem, spot, strike)):
        return None
    today = now.date()
    nxt = next_session(today)
    left = sessions_left(today, exp)
    exp_dt = datetime(exp.year, exp.month, exp.day, *close_hm)
    yr = 365 * 24 * 3600
    t_now = max((exp_dt - now.replace(tzinfo=None)).total_seconds(), 600) / yr
    t_next = max((exp_dt - datetime(nxt.year, nxt.month, nxt.day, 9, 15)).total_seconds(), 600) / yr
    lo, hi = 0.01, 5.0
    if not (_bs(spot, strike, t_now, lo, typ) <= prem <= _bs(spot, strike, t_now, hi, typ)):
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if _bs(spot, strike, t_now, mid, typ) < prem else (lo, mid)
    v = max(_bs(spot, strike, t_next, (lo + hi) / 2, typ), 0.05) if nxt <= exp else 0.0
    gap = (nxt - today).days
    weekday_gap = any(not (today + timedelta(days=i)).weekday() >= 5 for i in range(1, gap))
    return {"next": nxt, "gap_days": gap, "sessions_left": left, "value_next": round(v * 20) / 20,
            "loss_pct": round((1 - v / prem) * 100), "holiday": weekday_gap}


def warning(o, kind):
    """One plain line about holding overnight, or '' when it doesn't matter much."""
    if not o or o["loss_pct"] < 15 or o["sessions_left"] > 5:
        return ""
    why = ("a holiday" if o["holiday"] else "the weekend") if o["gap_days"] > 1 else "one night"
    return (f"Held to {o['next']:%a %d %b} (after {why}) this {kind} would be worth about ₹{o['value_next']:,.2f} "
            f"if the price doesn't move: about {o['loss_pct']}% lost to time; {o['sessions_left']} session"
            f"{'s' if o['sessions_left'] != 1 else ''} to expiry including today.")
