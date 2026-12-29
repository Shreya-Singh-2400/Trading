"""All your open positions together (stocks, stock options, index options, MCX): P&L now, what you'd lose
if every stop were hit, how many have no Groww stop-loss, and which way the whole book leans.

Stops: your Groww stop-loss where one is placed; else the card's stop for stock and MCX positions (the one
hit first); for index options, which have their own cards on the Index F&O tab, the premium stop % that has
worked best on your trades (stop_review), marked as an estimate."""
import math

import instruments
import my_positions
import stop_review


def _tick_up(v):
    return math.ceil(round(v * 20, 6)) / 20


def card_stop(p):
    """The stop the position card would exit at, as a price of the contract itself (or None)."""
    long_ = (p.get("quantity") or 0) > 0
    if p.get("type") in ("EQ", "FUT"):
        return p.get("stop")
    c = [v for v in ((p.get("prem") or {}).get("stop"), p.get("pstop")) if v]
    return (max(c) if long_ else min(c)) if c else None


def _index_rows(provider, now):
    """Index option / future positions from Groww's F&O read, with live prices and an estimated stop."""
    rows, _ = my_positions._read(provider, "stocks")
    df = instruments.load(provider)
    out = []
    for r in rows:
        if r.get("segment") != "FNO":
            continue
        d = instruments.describe(df, r["trading_symbol"]) or {}
        if d.get("underlying") not in my_positions.INDICES:
            continue
        out.append(dict(r, **d))
    if not out:
        return []
    ltp = {}
    by_ex = {}
    for r in out:
        by_ex.setdefault(r.get("exchange") or "NSE", []).append(r["trading_symbol"])
    for ex, syms in by_ex.items():
        try:
            ltp.update(provider.ltps("FNO", ex, syms))
        except Exception:
            pass
    s = stop_review.summary()
    pct = s["best"] if s["n"] >= stop_review.ADAPT_AFTER and s.get("best") else 25
    for r in out:
        r["ltp"] = ltp.get(r["trading_symbol"])
        r["est_stop"] = round(r["avg"] * (1 - pct / 100) * 20) / 20 if r.get("type") in ("CE", "PE") and r["quantity"] > 0 else None
        r["est_pct"] = pct
    return out


def summary(provider, now):
    """{n, pnl, risk_here, risk_trade, no_stop, rising, falling, rows, estimated} or {} with no positions."""
    items = []
    for kind in ("stocks", "commodities"):
        try:
            got = my_positions.read(provider, kind, now) or {}
        except Exception:
            got = {}
        for p in got.get("positions") or []:
            g = p.get("groww_stop") or {}
            stop = g.get("stop") or card_stop(p)
            items.append(dict(sym=p["trading_symbol"], q=p["quantity"], avg=p.get("avg"), ltp=p.get("ltp"),
                              side=p.get("side") or 0, stop=stop, placed=bool(g.get("stop")),
                              known=p.get("groww_stop_known"), est=False))
    try:
        idx = _index_rows(provider, now)
    except Exception:
        idx = []
    ext = {}
    if idx:
        try:
            import data_provider
            fn = getattr(provider, "external_stops", None) or (
                lambda: data_provider.GrowwDataProvider.external_stops(provider))
            ext = fn() or {}
        except Exception:
            ext = {}
    for r in idx:
        g = ext.get(r["trading_symbol"]) or {}
        typ = r.get("type") or "FUT"
        side = (1 if r["quantity"] > 0 else -1) * (-1 if typ == "PE" else 1)
        items.append(dict(sym=r["trading_symbol"], q=r["quantity"], avg=r.get("avg"), ltp=r.get("ltp"), side=side,
                          stop=g.get("stop") or r.get("est_stop"), placed=bool(g.get("stop")), known=True,
                          est=not g.get("stop") and r.get("est_stop") is not None, est_pct=r.get("est_pct")))
    if not items:
        return {}
    pnl = risk_here = risk_trade = 0.0
    missing_stop = 0
    for it in items:
        if it["ltp"] and it["avg"]:
            pnl += (it["ltp"] - it["avg"]) * it["q"]
        if it["stop"] and it["ltp"] and it["avg"]:
            here = (it["stop"] - it["ltp"]) * it["q"]
            risk_here += min(here, 0)
            risk_trade += (it["stop"] - it["avg"]) * it["q"]
        elif not it["stop"]:
            missing_stop += 1
    return {"n": len(items), "pnl": pnl, "risk_here": risk_here, "risk_trade": risk_trade,
            "no_stop": sum(1 for it in items if it["known"] and not it["placed"]),
            "unknown_stop": missing_stop,
            "rising": sum(1 for it in items if it["side"] > 0), "falling": sum(1 for it in items if it["side"] < 0),
            "estimated": [it["sym"] for it in items if it["est"]],
            "est_pct": next((it.get("est_pct") for it in items if it["est"]), None)}


def lean_note(s):
    """A warning when the whole book is one bet (3+ positions, all the same way), else ''."""
    n, up, dn = s.get("n", 0), s.get("rising", 0), s.get("falling", 0)
    if n >= 3 and (up == n or dn == n):
        way = "fall" if dn == n else "rise"
        other = "bounce" if dn == n else "drop"
        return (f"All {n} gain only if prices {way}: it's one bet split {n} ways, so a {other} hits them all "
                f"together. Think twice before adding another one the same way.")
    if n >= 4 and max(up, dn) >= n - 1:
        way = "fall" if dn > up else "rise"
        return f"{max(up, dn)} of {n} gain only if prices {way}: most of your book is one bet."
    return ""
