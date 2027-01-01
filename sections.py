"""
The Commodities and Stocks sections: news + chart reads from markets.py, drawn as cards.
Read-only: they suggest; you place the trade in the Groww app (or later from here).
"""

from html import escape

import streamlit as st

import ask
import config
import markets
import my_positions
from ui_theme import fmt, html

ACTION = {"BUY_CALL": ("Buy call", "var(--call)"), "BUY_PUT": ("Buy put", "var(--put)"),
          "BUY": ("Buy call / buy intraday", "var(--call)"), "SELL": ("Buy put / sell intraday", "var(--put)"),
          "NO_TRADE": ("No trade", "var(--wait)")}

CSS = """
<style>
.stApp::before { content: none !important; }   /* no index watermark on these pages */
/* leftovers from Index F&O while this page draws. This page never draws these, so they're hidden outright
   (not only once marked stale, which can take a moment) */
/* and anything else left over (charts, news...): a stale element that holds none of this page's own parts */
[data-stale="true"]:not(:has(.sec-note, .sec-h, .sec-empty, .cmd, .stk, .pos.mine, .facts, .pfbox, .pf-empty, [class*="st-key-secrefresh_"],
  .st-key-alerts_bell, .st-key-section, .brand)):not(.st-key-alerts_bell):not([class*="st-key-secrefresh_"]),
.st-key-main_grid, .st-key-index_row, .st-key-asof_row, .st-key-col_head, .st-key-refresh_btn, .st-key-news_fab,
[data-stale="true"]:has(.st-key-news_fab),
[data-testid="stExpander"], [data-testid="stElementContainer"]:has(> [data-testid="stExpander"]),
[data-stale="true"]:has(.st-key-main_grid, .st-key-index_row, .st-key-asof_row, .st-key-col_head, .pos:not(.mine), .ticket, .fc)
{ display: none !important; }
[class*="st-key-secrefresh_"] p.sec-note { margin: 0 !important; padding: 0 !important; }
[class*="st-key-secrefresh_"] [data-testid="stMarkdownContainer"] { margin: 0; }
.sec-note { color: var(--muted); font-size: .86rem; margin: -.2rem 0 1rem; }
.cmd { background: var(--surface); border: 1px solid var(--line); border-radius: 20px; padding: 16px 18px; margin-bottom: 1rem;
  border-top: 3px solid var(--tone); container-type: inline-size; }
.cmd .top { display: flex; justify-content: space-between; align-items: baseline; gap: .6rem; flex-wrap: wrap; }
.cmd .nm { font-weight: 800; font-size: 1.25rem; }
.cmd .ct { color: var(--muted); font-size: .8rem; }
.cmd .px { font-weight: 800; font-size: 1.5rem; font-variant-numeric: tabular-nums; }
.cmd .chg { font-weight: 700; font-variant-numeric: tabular-nums; }
.cmd .verdict { font-weight: 900; font-size: 1.6rem; color: var(--tone); margin: .5rem 0 .1rem; }
.cmd .why { font-size: .92rem; line-height: 1.45; }
.cmd .lv { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin: .7rem 0; }
.cmd .lv div { border: 1px solid var(--line); border-radius: 12px; padding: 7px 10px; font-variant-numeric: tabular-nums; }
.cmd .lv small, .cmd .facts small { display: block; color: var(--muted); font-size: .72rem; }
.cmd .facts { display: flex; flex-wrap: wrap; gap: .3rem 1.1rem; font-size: .86rem; margin: .5rem 0; font-variant-numeric: tabular-nums; }
.cmd .opt { border: 1px dashed color-mix(in srgb, var(--tone) 55%, transparent); border-radius: 12px; padding: 8px 11px;
  font-size: .9rem; margin-top: .3rem; }
.cmd ul, .stk ul { list-style: none; padding: 0; margin: .6rem 0 0; }
.cmd li, .stk li { font-size: .84rem; padding: .3rem 0; border-top: 1px solid rgba(255,255,255,.05); line-height: 1.35; }
.cmd li a, .stk li a { color: var(--text); text-decoration: none; }
.cmd li a:hover, .stk li a:hover { text-decoration: underline; }
.tn { font-weight: 800; margin-right: .3rem; }
.tn.up { color: var(--call); } .tn.dn { color: var(--put); } .tn.nt { color: var(--muted); }
.cmd .tm, .stk .tm { color: var(--muted); font-size: .74rem; margin-left: .3rem; }
.stk { background: var(--surface); border: 1px solid var(--line); border-radius: 18px; padding: 14px 16px; margin-bottom: .9rem;
  border-left: 4px solid var(--tone); }
.stk .top { display: flex; justify-content: space-between; gap: .6rem; flex-wrap: wrap; align-items: baseline; }
.stk .nm { font-weight: 800; font-size: 1.1rem; } .stk .co { color: var(--muted); font-size: .8rem; margin-left: .4rem; }
.stk .act { font-weight: 900; color: var(--tone); }
.stk .facts { display: flex; flex-wrap: wrap; gap: .25rem 1rem; font-size: .86rem; margin: .35rem 0; font-variant-numeric: tabular-nums; }
.stk .facts b { font-weight: 700; }
.plan { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; margin: .6rem 0 .3rem;
  container-type: inline-size; }
.plan > div { border: 1px solid var(--line); border-radius: 12px; padding: 7px 10px; font-variant-numeric: tabular-nums;
  font-weight: 700; min-width: 0; }
.plan > div.bad { border-color: color-mix(in srgb, var(--put) 55%, transparent); }
.plan > div.good { border-color: color-mix(in srgb, var(--call) 45%, transparent); }
.plan small { display: block; color: var(--muted); font-size: .72rem; font-weight: 500; }
.plan em { display: block; color: var(--muted); font-size: .72rem; font-style: normal; font-weight: 400; line-height: 1.3; }
@media (max-width: 1100px) { .plan { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
[class*="st-key-secrefresh_"] { justify-content: flex-start; margin: -.4rem 0 .8rem; width: auto; }
[class*="st-key-secrefresh_"] [class*="st-key-refresh_btn"] { width: auto; flex: 0 0 auto; }
.pos .deadline { color: var(--wait); font-size: .72rem; font-weight: 700; border: 1px dashed color-mix(in srgb, var(--wait) 55%, transparent);
  border-radius: 999px; padding: 1px 8px; white-space: nowrap; }
.sec-h { font-weight: 800; font-size: 1.15rem; margin: .4rem 0 .6rem; }
.sec-empty { color: var(--muted); border: 1px dashed var(--line); border-radius: 14px; padding: 12px 14px; margin-bottom: 1rem; }
/* "Ask Claude" sits inside the bottom of its card: the card gets room at the bottom, the button moves up into it */
[class*="st-key-stk_"]:has([class*="st-key-ask_"]) .stk,
[class*="st-key-cmd_card_"]:has([class*="st-key-ask_"]) .cmd,
[class*="st-key-pos_card_"]:has([class*="st-key-ask_"]) .pos { padding-bottom: 2.9rem !important; }
/* the button's pull-up shortens its box, so give each card its own gap below (else cards almost touch) */
[class*="st-key-stk_"]:has([class*="st-key-ask_"]), [class*="st-key-cmd_card_"]:has([class*="st-key-ask_"]),
[class*="st-key-pos_card_"]:has([class*="st-key-ask_"]) { margin-bottom: 1.9rem; }
[class*="st-key-stk_"] [class*="st-key-ask_"], [class*="st-key-cmd_card_"] [class*="st-key-ask_"],
[class*="st-key-pos_card_"] [class*="st-key-ask_"] { margin-top: -3.6rem; padding-left: 1.2rem; position: relative; z-index: 2; }
[class*="st-key-ask_"] button{min-height:0;padding:.1rem .6rem;font-size:.84rem;border-radius:999px;
  border:1px solid color-mix(in srgb, var(--accent) 45%, transparent) !important;opacity:.9}
[class*="st-key-ask_"] button:hover{opacity:1;background:color-mix(in srgb, var(--accent) 14%, transparent)}
.checks{display:flex;flex-wrap:wrap;gap:.35rem .45rem;align-items:center;margin:.35rem 0 .55rem}
.checks .grade{font-weight:800;font-size:.95rem;padding:.18rem .7rem;border-radius:999px;letter-spacing:.01em}
.checks .g-strong{background:var(--accent,#da70d6);color:#14101c}
.checks .g-fair{border:1.5px solid var(--accent,#da70d6);color:var(--accent,#da70d6)}
.checks .g-weaker{border:1.5px solid var(--wait);color:var(--wait)}
.checks .chk{font-size:.82rem;font-weight:600;padding:.12rem .55rem;border-radius:999px;background:rgba(255,255,255,.05)}
.checks .chk.ok{color:var(--text)}
.checks .chk.no{color:var(--wait)}
.checks .chk.mid{color:var(--muted);font-weight:500}
</style>
"""


def _spark_line(pts, w=260, h=34):
    lo, hi = min(pts), max(pts)
    span = (hi - lo) or 1
    xy = " ".join(f"{i * w / (len(pts) - 1):.1f},{h - (p - lo) / span * h:.1f}" for i, p in enumerate(pts))
    col = "var(--call)" if pts[-1] >= pts[0] else "var(--put)"
    return (f'<svg width="100%" height="{h}" viewBox="0 0 {w} {h}" preserveAspectRatio="none">'
            f'<polyline fill="none" stroke="{col}" stroke-width="1.8" points="{xy}"/></svg>')


def _tone_mark(t):
    return ('<span class="tn up">▲</span>' if t > 0 else '<span class="tn dn">▼</span>' if t < 0
            else '<span class="tn nt">•</span>')


def _heads(items, n=4):
    if not items:
        return ""
    def ai_tag(h):
        a = h.get("ai")
        if not a:
            return ""
        d = {"up": "up", "down": "down"}.get(a["dir"], "no clear effect")
        bits = [f"AI: {d}", ("strength " + str(a["strength"])) if a["strength"] else "",
                "gives a reason" if a["reason"] else "price report only", "already priced in" if a["priced_in"] else "",
                {"sector": "whole-sector news", "market": "whole-market news"}.get(a.get("scope"), "")]
        return (f'<span class="tm" style="display:block">{escape(" · ".join(b for b in bits if b))}'
                + (f' — {escape(a["why"])}' if a.get("why") else "") + "</span>")
    lis = "".join(f'<li>{_tone_mark(h["tone"])}<a href="{escape(h.get("link") or "#")}" target="_blank" rel="noopener">'
                  f'{escape(h["title"])}</a><span class="tm">{escape(h.get("source", ""))} {escape(h.get("time", ""))}</span>'
                  f'{ai_tag(h)}</li>'
                  for h in items[:n])
    return f"<ul>{lis}</ul>"


def _pct(v):
    if v is None:
        return "–"
    col = "var(--call)" if v >= 0 else "var(--put)"
    return f'<span style="color:{col}">{"+" if v >= 0 else "−"}{abs(v):.2f}%</span>'


def _event_line(c):
    e = c.get("next_event")
    if not e:
        return ""
    return (f'<div class="facts"><span><small>Next big event (Forex Factory)</small>{escape(e["currency"])} '
            f'{escape(e["title"])} at {e["time"]:%a %H:%M}</span></div>')


def _plan(x, unit_note="", exit_by="15:15"):
    """Entry, stop, two targets and the exit rule, as a small grid."""
    side = 1 if x.get("action") in ("BUY", "BUY_CALL") else -1
    buy = "Buy" if x.get("action") in ("BUY", "BUY_CALL") else "Sell"
    if x.get("action") in ("BUY_CALL", "BUY_PUT"):
        buy = "Enter"
    if x.get("action") in ("BUY", "SELL"):
        buy = "Enter"
        unit_note = unit_note or " (share price)"
    word = "above" if side > 0 else "below"
    return html(
        '<div class="plan">',
        (f'<div><small>Enter only {word}{escape(unit_note)}</small>₹{fmt(x["entry"])}<em>after it breaks today\'s '
         f'{"high" if side > 0 else "low"}; not {word} ₹{fmt(x["chase"])}</em></div>' if x.get("entry_above") else
         f'<div><small>{buy} now{escape(unit_note)}</small>₹{fmt(x["entry"])}<em>don\'t chase {word} ₹{fmt(x["chase"])}</em></div>'),
        f'<div class="bad"><small>Stop-loss ({abs(x["stop"] / x["entry"] - 1) * 100:.1f}% away)</small>₹{fmt(x["stop"])}'
        f'<em>exit at once if hit</em></div>',
        f'<div class="good"><small>Target 1</small>₹{fmt(x["t1"])}<em>book half, move stop to entry</em></div>',
        f'<div class="good"><small>Target 2</small>₹{fmt(x["target"])}<em>exit the rest; or by {exit_by}</em></div>',
        "</div>",
    )


def commodity_card(c):
    return failed_note(c) + _commodity_card(c)


def _commodity_card(c):
    if c.get("error"):
        return html(f'<div class="cmd" style="--tone:var(--muted)"><div class="top"><span class="nm">{escape(c["name"])}</span>'
                    f'<span class="ct">{escape(c.get("contract") or "")}</span></div>',
                    f'<p class="sec-note">{escape(friendly_error(c["error"]))}</p></div>')
    word, tone = ACTION[c["action"]]
    lv = ""
    if c.get("stop") and c.get("entry"):
        lv = (_plan(c, f" ({c['name'].lower()} futures price)", exit_by="23:00")
              + '<p class="sec-note">Levels are on the futures price; manage the option by them.</p>')
    opt = ""
    if c.get("option"):
        o = c["option"]
        cost = (o["premium"] or 0) * (o.get("lot") or 0)
        opt = (f'<div class="opt"><b>Suggested option:</b> {escape(str(o["trading_symbol"]))} '
               f'(strike {fmt(o.get("strike"), 0)}, expires {escape(o["expiry"])})'
               + (f' · premium ₹{fmt(o["premium"])}, lot {o.get("lot"):.0f} ≈ ₹{cost:,.0f}' if o.get("premium") and o.get("lot") else "")
               + "</div>")
    return html(
        f'<div class="cmd" style="--tone:{tone}">',
        f'<div class="top"><span class="nm">{escape(c["name"])}</span>'
        f'<span class="ct">{escape(str(c["contract"]))} · expires {escape(c["expiry"])} · as of {escape(c.get("asof", ""))}</span></div>',
        (f'<div>{_spark_line(c["spark"])}</div>' if len(c.get("spark") or []) > 3 else ""),
        f'<div class="top"><span class="px">₹{fmt(c["ltp"])}</span><span class="chg">{_pct(c.get("chg_pct"))} vs yesterday</span></div>',
        f'<div class="facts"><span><small>Open</small>{fmt(c["open"])}</span><span><small>High</small>{fmt(c["high"])}</span>'
        f'<span><small>Low</small>{fmt(c["low"])}</span><span><small>From open</small>{_pct(c.get("from_open"))}</span>'
        f'<span><small>Last 15 min</small>{_pct(c.get("mom15")) if c.get("mom15") is not None else "building…"}</span></div>',
        _event_line(c),
        f'<div class="verdict">{word}</div>',
        f'<div class="why">{escape(c["why"])}</div>',
        lv, opt,
        _heads(c.get("headlines")),
        (f'<p class="sec-note">News: {escape(c["news_error"])}</p>' if c.get("news_error") else ""),
        "</div>",
    )


def _breakout_card(b):
    up = b["side"] > 0
    tone = "var(--call)" if up else "var(--put)"
    state = ("still beyond it" if b.get("still") else "back inside the range: wait or skip")
    plan = _plan(dict(b, action="BUY" if up else "SELL")) if b.get("still") else ""
    heads = "".join(f'<li>{escape(h["title"])}</li>' for h in b.get("headlines") or [])
    return html(
        f'<div class="stk" style="--tone:{tone}">',
        f'<div class="top"><span class="nm">{escape(b["symbol"])} <span class="co">{escape(b.get("name", ""))}</span></span>'
        f'<span class="act" style="color:{tone}">{"Breakout up" if up else "Breakdown"} at {escape(b["at"])}</span></div>',
        f'<div class="facts"><span>₹{fmt(b["ltp"])}</span><span style="color:var(--muted)">opening range '
        f'₹{fmt(b["range_lo"])}–₹{fmt(b["range_hi"])} (09:15–09:45) · crossed at ₹{fmt(b["price_at"])} · {state}</span></div>',
        plan,
        f'<ul>{heads}</ul>' if heads else "",
        "</div>",
    )


def _groww_stop_line(p):
    """The stop-loss you placed in Groww for this contract, if any."""
    g = p.get("groww_stop")
    if g and g.get("stop"):
        kind = {"SL": "SL", "SL_M": "SL-M", "GTT": "GTT", "OCO": "OCO"}.get(str(g.get("kind", "")).upper(), g.get("kind", "SL"))
        diff = (g["stop"] / p["avg"] - 1) * 100 if p.get("avg") else None
        try:
            q = abs(float(g.get("quantity") or p["quantity"]))
        except (TypeError, ValueError):
            q = abs(p["quantity"])
        sign = 1 if p["quantity"] > 0 else -1
        total = (g["stop"] - p["avg"]) * q * sign if p.get("avg") else None
        more = (g["stop"] - p["ltp"]) * q * sign if p.get("ltp") else None

        def rs(v):
            return f'{"+" if v >= 0 else "−"}₹{abs(v):,.0f}'
        if total is not None and total < 0:
            hit = (f' If it\'s hit: <b style="color:var(--put)">{rs(total)}</b> on this trade'
                   + (f' ({rs(more)} from here)' if more is not None and more < 0 else "") + ", before charges.")
        elif total is not None:
            hit = f' If it\'s hit: <b style="color:var(--call)">{rs(total)}</b> locked in, before charges.'
        else:
            hit = ""
        return (f'<p class="sec-note" style="margin:6px 0 0"><b>Groww stop-loss:</b> ₹{fmt(g["stop"])} ({escape(str(kind))}'
                + (f', {diff:+.0f}% vs your price' if diff is not None else "")
                + (f', qty {int(q):,}' if q else "") + ") placed." + hit + "</p>")
    if p.get("groww_stop_known"):
        return ('<p class="sec-note" style="margin:6px 0 0;color:var(--wait)"><b>Groww stop-loss:</b> not placed. '
                + _sl_order_hint(p) + '</p>')
    return ""


def _breakeven_line(p):
    """Bought and in profit: the Groww stop that locks a no-loss trade, placed a normal swing back so an ordinary
    dip doesn't knock it out; or, while that isn't possible yet, how far the price still has to go."""
    import my_positions as mp
    q = abs(int(p["quantity"]))
    w = p.get("be_wait")
    t = p.get("be_trig")
    if not t and w and p.get("pnl", 0) > 0:
        return (f'<p class="sec-note" style="margin:6px 0 0"><b style="color:var(--wait)">Not yet locked:</b> a no-loss '
                f'stop (₹{w["be"]:,.2f}, your price + charges) would sit inside normal swings and get knocked out by an '
                f'ordinary dip. It becomes worth placing once the price is above about ₹{w["at"]:,.2f}. Until then keep '
                f'the stop below.</p>')
    if not t:
        return ""
    lim = _tick(t - 0.05)
    keep = (lim - p["avg"]) * q - mp.charges(p["avg"], q, lim)
    g = (p.get("groww_stop") or {}).get("stop")
    act = (f"Raise your Groww stop-loss from ₹{g:,.2f} to" if g else "Set a Groww stop-loss:")
    room = f" ({escape(p['be_note'])})" if p.get("be_note") else ""
    return (f'<p class="sec-note" style="margin:6px 0 0"><b style="color:var(--call)">Lock it at no loss:</b> '
            f'it\'s up {p.get("pnl_pct", 0):.0f}%. {act} <b>Sell SL, trigger ₹{t:,.2f}, limit ₹{lim:,.2f}</b>, qty {q:,}{room}. '
            f'If it\'s hit you keep about {"+" if keep >= 0 else "−"}₹{abs(keep):,.0f} after Groww\'s charges. '
            f'Raise it as the price climbs.</p>')


def _tick(v):
    return round(max(v, 0.05) * 20) / 20


def _sl_order_hint(p):
    """The SL order to place in Groww for this position: the card's stop as the trigger, a limit a little past it.
    Groww refuses a sell stop at or above the current price (a buy stop at or below it), so that case says so."""
    q, ltp = p.get("quantity") or 0, p.get("ltp")
    if not q or not ltp or p.get("be_trig"):
        return ""            # in profit: the breakeven line says what to place
    long_ = q > 0
    if p.get("type") in ("EQ", "FUT"):
        trig = p.get("stop")
    else:
        cands = [v for v in ((p.get("prem") or {}).get("stop"), p.get("pstop")) if v]
        trig = (max(cands) if long_ else min(cands)) if cands else None   # whichever is hit first
    if not trig:
        return ""
    trig = _tick(trig)
    side = "Sell" if long_ else "Buy"
    if (long_ and trig >= ltp) or (not long_ and trig <= ltp):
        return (f'The card\'s stop (₹{trig:,.2f}) is already {"above" if long_ else "below"} the price (₹{ltp:,.2f}), '
                f'so Groww won\'t accept it as a stop-loss: the card\'s rule says exit.')
    gap = _tick(max(trig * 0.03, 0.05))
    lim = _tick(trig - gap if long_ else trig + gap)
    loss = (trig - p["avg"]) * q if p.get("avg") else None
    if loss is None:
        tail = ""
    elif abs(loss) < 1:
        tail = " If it's hit: about breakeven, before charges."
    else:
        tail = (f' If it\'s hit: about <b style="color:var(--{"put" if loss < 0 else "call"})">'
                f'{"−" if loss < 0 else "+"}₹{abs(loss):,.0f}</b> on this trade, before charges.')
    return (f'Place: <b>{side} SL, trigger ₹{trig:,.2f}, limit ₹{lim:,.2f}</b>, qty {abs(int(q)):,} '
            f'(the limit sits a little past the trigger so it fills on a fast move).' + tail)


def _contract_box(r):
    """Which option to use for this trade, what it costs, and where it would be at the stop and targets."""
    c = r.get("contract")
    if not c:
        return ""
    kind = "call" if c["type"] == "CE" else "put"
    exp = c["expiry"].strftime("%d %b")
    why = (f"nearest strike to the price, {exp} expiry ({c['sessions']} sessions left)" if c["sessions"] >= 3 else
           f"{exp} expiry")
    prem = (f'premium ₹{fmt(c["premium"])}' + (f' · 1 lot ({c["lot"]:,}) ≈ ₹{c["cost"]:,}' if c.get("cost") else "")
            if c.get("premium") else "premium not read yet")
    at = " · ".join(f'{n} ≈ ₹{fmt(c[k])}' for k, n in (("at_stop", "at stop"), ("at_t1", "Target 1"), ("at_target", "Target 2"))
                    if c.get(k) is not None)
    b = c.get("budget")
    if b:
        f = c.get("fit")
        if f and f["trading_symbol"] == c["trading_symbol"]:
            fit_line = f"Fits your ₹{b:,.0f} a lot."
        elif f:
            fit_line = (f"Within ₹{b:,.0f} a lot: {r['symbol']} {f['strike']:g} {c['type']} at ₹{fmt(f['premium'])} "
                        f"(1 lot ≈ ₹{f['cost']:,}" + (f", ≈ ₹{fmt(f['at_t1'])} at Target 1" if f.get("at_t1") else "") +
                        "). Further from the price, so it gains less per point.")
        else:
            cheap = c.get("cheapest_ok")
            fit_line = (f"Nothing worth using fits ₹{b:,.0f} a lot" + (f" (the cheapest that still follows the stock costs "
                        f"≈ ₹{cheap:,} a lot)" if cheap else "") + ": skip this one, or trade the shares in a size you're "
                        "comfortable with.")
    else:
        fit_line = ""
    far = c.get("too_far")
    exp_note = ""
    try:
        import decay
        from data_provider import now_ist
        _today = now_ist().date()
        if c["expiry"] and c["sessions"] >= 3:
            exp_note = ("This month's contracts expire within 2 sessions: Groww may block new buys near the strike "
                        "(they can end in the money and need delivery) and closes open stock options after 1:00 PM on "
                        "expiry day, so next month's is suggested.") if c.get("skipped_near") else ""
    except Exception:
        pass
    avoid = (f'Avoid strikes {"above" if c["type"] == "CE" else "below"} {fmt(far)} (Target 2) or the expiry ending '
             "in under 3 sessions: they barely gain on this trade and lose fast to time.") if far else ""
    return (f'<div class="facts" style="flex-direction:column;align-items:flex-start;gap:2px">'
            f'<span><b>Suggested contract: {escape(r["symbol"])} {c["strike"]:g} {c["type"]}</b> '
            f'<span style="color:var(--muted)">({escape(why)}) · {escape(prem)}</span></span>'
            + (f'<span style="color:var(--muted)">{kind.capitalize()} premium {escape(at)} (estimates)</span>' if at else "")
            + (f'<span>{escape(fit_line)}</span>' if fit_line else "")
            + (f'<span style="color:var(--wait)">{escape(avoid)}</span>' if avoid else "")
            + (f'<span style="color:var(--muted)">{escape(exp_note)}</span>' if exp_note else "") + "</div>")


def _priced_line(r):
    """Has the market already priced the news in? Checked against the price since the headline."""
    p = r.get("priced")
    since = ""
    if p:
        from datetime import date as _d
        since = _d.fromisoformat(p["since"]).strftime("%d %b")
    if p and p["state"] == "priced":
        return (f'<div class="facts" style="color:var(--wait)">Priced in: since the news (from the {since} close) it has '
                f'already moved {p["move_pct"]:+.1f}% its way, {p["atrs"]:.1f}× a normal day\'s range. Treat this trade as weaker.</div>')
    if p and p["state"] == "partly":
        return (f'<div class="facts" style="color:var(--wait)">Partly priced in: {p["move_pct"]:+.1f}% its way since the news '
                f'(from the {since} close), {p["atrs"]:.1f}× a normal day\'s range.</div>')
    if p and p["state"] == "not_yet":
        return (f'<div class="facts" style="color:var(--muted)">Not priced in yet: only {p["move_pct"]:+.1f}% its way since the '
                f'news (from the {since} close), {max(p["atrs"], 0):.1f}× a normal day\'s range.</div>')
    if r.get("old_news_only"):
        return ('<div class="facts" style="color:var(--wait)">The news is from before yesterday\'s close and the move since '
                "can't be checked yet: the market may already have priced it in, so treat this trade as weaker.</div>")
    if r.get("ai_priced_in"):
        return ('<div class="facts" style="color:var(--wait)">The AI reads this news as already priced in (it reports a move '
                "that has happened, with no new reason), so treat this trade as weaker.</div>")
    return ""


def _checks(r):
    """The grade as a badge, then the checks that make a trade worth taking, each ticked or crossed."""
    from data_provider import now_ist
    g = r["strength"]
    badge = f'<span class="grade g-{g.lower()}">{g} trade</span>'
    rows = []

    def chk(ok, text):
        rows.append(f'<span class="chk {"ok" if ok else "no" if ok is False else "mid"}">'
                    f'{"✓" if ok else "✗" if ok is False else "–"} {text}</span>')
    if r.get("broad_only") and not r.get("has_cause"):
        chk(False, f"Only whole-{r['broad_only']} news, nothing about the company itself")
    else:
        chk(bool(r.get("has_cause")), "News gives a reason" if r.get("has_cause") else "News only reports the price")
    t, side = r.get("trend"), 1 if r.get("action") == "BUY" else -1
    chk(True if t == side else False if t == -side else None,
        "Trend before today agrees" if t == side else "Against the trend before today" if t == -side else "No clear trend before today")
    chk(not r.get("late"), "Not late" if not r.get("late") else "Late: already moved a lot")
    rp = r.get("risk_pct") or 0
    chk(rp >= 1.5, f"Stop {rp:.1f}% away" + ("" if rp >= 1.5 else " (tight: normal swings can hit it)"))
    now = now_ist()
    if now.weekday() < 5 and (now.hour, now.minute) < (9, 45):
        chk(False, "Before 9:45: opening range not set yet")
    return f'<div class="checks">{badge}{"".join(rows)}</div>'


def stock_card(r):
    word, tone = ACTION.get(r.get("action") or "NO_TRADE")
    lv = _plan(r) if r.get("stop") and r.get("entry") else ""
    return html(
        f'<div class="stk" style="--tone:{tone}">',
        f'<div class="top"><span><span class="nm">{escape(r["symbol"])}</span><span class="co">{escape(r["name"])}</span></span>'
        f'<span class="act">{word if r.get("action") else ""}</span></div>',
        f'<div class="facts"><span>₹<b>{fmt(r["ltp"])}</b></span><span>from open {_pct(r["from_open"])}</span>'
        f'<span>vs yesterday {_pct(r.get("chg_pct"))}</span><span>day {fmt(r["low"])} – {fmt(r["high"])}</span></div>',
        (f'<div class="facts"><span><b style="color:{"var(--call)" if r["early"] > 0 else "var(--put)"}">Early: news strong '
         f'({"up" if r["early"] > 0 else "down"}), waiting for the chart</b></span><span style="color:var(--muted)">'
         f'{escape(r.get("early_why", ""))}. You\'ll get an alert when it starts moving.</span></div>' if r.get("early") else ""),
        (f'<div class="facts" style="color:var(--call)"><b>Moving now: it was on the early list.</b></div>'
         if r.get("was_early") and r.get("action") else ""),
        _priced_line(r) if r.get("action") or r.get("early") else "",
        (f'<div class="facts" style="color:var(--wait)"><b>{escape(r["late"].split(":")[0])}:</b>'
         f'{escape(r["late"].split(":", 1)[1])}</div>' if r.get("late") and r.get("action") else ""),
        _checks(r) if r.get("action") and r.get("strength") else "",
        lv,
        (f'<div class="facts" style="color:var(--put)"><b>F&amp;O ban today:</b> NSE allows no new futures or options '
         f'positions in {escape(r["symbol"])} (only exits). The shares trade normally.</div>' if r.get("fo_ban") else
         _contract_box(r) if r.get("action") else ""),
        (f'<div class="facts" style="color:var(--muted)">{escape(r["note"])}</div>' if r.get("note") else ""),
        _heads(r.get("headlines"), 3),
        "</div>",
    )


@st.cache_resource
def _jobs():
    """Background reads shared by every open screen, so the page never waits on Groww or the news sites."""
    from concurrent.futures import ThreadPoolExecutor
    return {"pool": ThreadPoolExecutor(max_workers=3), "futs": {}, "res": {}, "force": set()}


def _bg(key, fn, max_age=55):
    """The latest result for `key` (refreshed in the background every ~max_age s), or None while the
    first read is still running."""
    import time as _t
    j = _jobs()
    fut = j["futs"].get(key)
    if fut is not None and fut.done():
        try:
            new = fut.result()
        except Exception as exc:
            new = {"error": str(exc)[:160]}
        prev = (j["res"].get(key) or (0, None))[1]
        if isinstance(new, dict) and new.get("error") and isinstance(prev, dict) and prev and not prev.get("error"):
            # a failed refresh: keep showing the last good read, with a note (retried at the next refresh)
            good_at = prev.get("_good_at") or (j["res"].get(key) or (0,))[0]
            new = dict(prev, _failed="Couldn't update: " + friendly_error(new["error"]), _good_at=good_at)
        elif isinstance(new, dict) and not new.get("error"):
            new = dict(new, _good_at=_t.time())
        j["res"][key] = (_t.time(), new)
        j["futs"].pop(key, None)
        fut = None
    have = j["res"].get(key)
    if fut is None and (have is None or _t.time() - have[0] > max_age or key in j["force"]):
        j["force"].discard(key)
        j["futs"][key] = j["pool"].submit(fn)
    return have[1] if have else None


def friendly_error(msg):
    """Groww / network failures in plain words."""
    m = str(msg or "")
    low = m.lower()
    if any(w in low for w in ("max retries", "connectionpool", "connection", "timed out", "timeout", "name resolution",
                              "temporarily", "502", "503", "504", "remote end closed")):
        return "Groww didn't answer just now (internet or Groww busy). Trying again automatically."
    if "429" in low or "rate" in low:
        return "Groww asked us to slow down for a moment. Trying again automatically."
    return m


def failed_note(r):
    """'Couldn't update at hh:mm …; showing the last good read from hh:mm', or ''."""
    import time as _t
    if not isinstance(r, dict) or not r.get("_failed"):
        return ""
    at = _t.strftime("%H:%M:%S", _t.localtime(r.get("_good_at") or _t.time()))
    return (f'<p class="sec-note" style="color:var(--wait)">{escape(r["_failed"])} Showing the last good read '
            f'from {at}.</p>')


FIRST_NOTE = " (the first time also downloads Groww's contract list, about a minute)"


def _loading(name, first):
    extra = escape(FIRST_NOTE) if first else ""
    return html(f'<div class="cmd" style="--tone:var(--line)"><div class="top"><span class="nm">{escape(name)}</span></div>',
                f'<p class="sec-note">Reading from Groww{extra}…</p></div>')


def _refresh_row(keys, label):
    """'Updated hh:mm:ss' and a Refresh button that starts fresh reads now."""
    import time as _t
    j = _jobs()
    got = [j["res"][k][0] for k in keys if k in j["res"]]
    busy = any(k in j["futs"] or k in j["force"] for k in keys)
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"secrefresh_{label}"):
        if st.button("", icon=":material/refresh:", key=f"refresh_btn_{label}"):
            j["force"].update(keys)        # fresh reads start now; the current results stay on screen meanwhile
            st.rerun(scope="fragment")
        st.markdown(f'<p class="sec-note" style="margin:0">'
                    + (f"Updated {_t.strftime('%d %b, %H:%M:%S', _t.localtime(min(got)))} IST" if got else "Not read yet")
                    + (" · refreshing…" if busy else "") + ". Refreshes every minute.</p>"
                    # the arrow goes round while the read runs (inside this always-there element, so nothing shifts)
                    + (__import__("ui_theme").SPIN_CSS.replace("KEY", f"refresh_btn_{label}") if busy else ""),
                    unsafe_allow_html=True)


def commodities_page(provider, now, bell=None):
    st.markdown(CSS, unsafe_allow_html=True)
    ask.dialog(provider)
    open_ = markets.mcx_open(now)
    st.markdown(f'<p class="sec-note">MCX, nearest futures contract. News: Google News per commodity (crude also gets '
                f'world news: Trump, Iran, Gulf shipping, sanctions) and Forex Factory\'s calendar (no trade 15 min before to '
                f'10 min after a big US release). A trade is suggested only when the news and the '
                f'chart point the same way. {"Market open (9:00–23:30)." if open_ else "MCX is closed now; this is the last session."} '
                "Updates every minute. Place orders in the Groww app.</p>", unsafe_allow_html=True)

    @st.fragment(run_every=5)
    def _head():
        if bell:
            bell()       # first, so it never swaps places with the refresh row (no second bell)
        _refresh_row([f"cmd_{k}" for k in markets.COMMODITIES], "cmd")
        alert_new_trades(provider)

    @st.fragment(run_every=_pos_every())
    def _pos():
        _my_positions(provider, "commodities", fast=True)      # your positions: every 2 s

    @st.fragment(run_every=5)
    def _live():
        from data_provider import now_ist
        first = not markets.instruments.CACHE.exists()
        st.markdown('<div class="sec-h" style="margin-top:1rem">Trades: news and chart</div>', unsafe_allow_html=True)
        cols = st.columns(2, gap="medium")
        for i, key in enumerate(markets.COMMODITIES):
            name = markets.COMMODITIES[key]["name"]
            c = _bg(f"cmd_{key}", lambda key=key: markets.commodity(provider, key, now_ist()),
                    max_age=55 if open_ else 900)
            with cols[i % 2]:
                with st.container(key=f"cmd_card_{key}"):
                    st.markdown(commodity_card(c) if c else _loading(name, first), unsafe_allow_html=True)
                    if c:
                        ask.button("trade", f"cmd_{key}", name, c, "commodities")
    _head()
    _pos()
    _live()


def stocks_page(provider, now, bell=None):
    st.markdown(CSS, unsafe_allow_html=True)
    ask.dialog(provider)
    open_ = now.weekday() < 5 and (9, 15) <= (now.hour, now.minute) < (15, 45)   # stock F&O to 15:45
    st.markdown('<p class="sec-note">NSE F&amp;O stocks, intraday. A trade is suggested only when a headline about the '
                "company (or its NSE filing) from the last 24 h (after a weekend or holiday: since the last trading day) and "
                "today's chart point the same way. News about a whole sector or the whole market (\"banks lead losses\", "
                "\"Sensex dips\") doesn't count: those stocks are only moving with their group, so they show in the news "
                "pane. Stop at today's low (high), "
                "but at least half the stock's normal daily range away; target 1.5× the risk. Each trade is graded Strong / Fair / "
                "Weaker: a headline that gives a reason (results, orders, approvals, ratings…) rather than just reporting the "
                "price, and the trend before today (Groww's daily candles: 5-day change, 20-day average) pointing the same "
                "way make it stronger."
                f'  {"Updates every minute." if open_ else "Market closed: this is the last session."} '
                "Place orders in the Groww app.</p>", unsafe_allow_html=True)

    @st.fragment(run_every=5)
    def _head():
        if bell:
            bell()       # first, so it never swaps places with the refresh row (no second bell)
        _refresh_row(["stocks"], "stk")
        alert_new_trades(provider)

    @st.fragment(run_every=_pos_every())
    def _pos():
        _my_positions(provider, "stocks", fast=True)      # your positions: every 2 s

    @st.fragment(run_every=5)
    def _live():
        from data_provider import now_ist
        r = _bg("stocks", lambda: markets.stocks(provider, now_ist()), max_age=25 if open_ else 900)
        if r is None:
            first = not markets.instruments.CACHE.exists()
            extra = escape(FIRST_NOTE) if first else ""
            st.markdown(f'<div class="sec-empty">Scanning the F&amp;O stocks and today\'s headlines{extra}…</div>',
                        unsafe_allow_html=True)
            return
        if r.get("error"):
            st.markdown(f'<div class="sec-empty">{escape(friendly_error(r["error"]))}</div>', unsafe_allow_html=True)
            return
        if r.get("_failed"):
            st.markdown(failed_note(r), unsafe_allow_html=True)
        st.markdown(f'<p class="sec-note">Scanned {r["scanned"]} of {r["listed"]} F&amp;O stocks, {r["news_count"]} '
                    f'news headlines (ET, Moneycontrol, Google News) and {r.get("filings_count", 0)} NSE company filings '
                    f'at {escape(r["asof"])}.'
                    + (f' News: {escape(r["news_error"])}.' if r.get("news_error") else "")
                    + (f' NSE: {escape(r["filings_error"])}.' if r.get("filings_error") else "") + "</p>", unsafe_allow_html=True)
        fb = r.get("fo_ban") or {}
        st.markdown('<p class="sec-note">' + (
            f'F&amp;O ban list ({escape(fb.get("date", ""))}): {escape(", ".join(fb["symbols"]))}: only exits allowed in their '
            'futures and options.' if fb.get("symbols") else
            ("NSE's F&amp;O ban list couldn't be read just now; check it before buying stock options." if fb.get("error")
             else "No stocks in the F&amp;O ban list today.")) + "</p>", unsafe_allow_html=True)
        if r.get("ai_status"):
            st.markdown(f'<p class="sec-note">{escape(r["ai_status"])}</p>', unsafe_allow_html=True)
        mr = r.get("model")
        st.markdown('<p class="sec-note">' + (escape(f'{mr["message"]} Trained {mr["trained"]} on {mr.get("stocks", "?")} stocks.')
                    if mr and mr.get("message") else "Stock model: first training runs after the market closes (15:45 retrain task; the laptop must be on). "
                    "Until then the grade uses the news and the trend before today only.") + "</p>", unsafe_allow_html=True)
        left, right = st.columns([1.2, 1], gap="medium")
        with left:
            if r.get("breakouts"):
                st.markdown('<div class="sec-h">Breakouts now: news stock leaving its opening range</div>',
                            unsafe_allow_html=True)
                for b in r["breakouts"]:
                    with st.container(key=f"stk_brk_{b['symbol']}"):
                        st.markdown(_breakout_card(b), unsafe_allow_html=True)
                        ask.button("trade", f"brk_{b['symbol']}", f"{b['symbol']} breakout", b, "stocks")
            st.markdown('<div class="sec-h">Trades: news and chart agree</div>', unsafe_allow_html=True)
            # Only what you can actually buy gets a full card: trades whose cheapest usable option costs more
            # than your Groww balance go in one short list below
            bal = _bg("balance", provider.get_balance, max_age=60)
            fits, big = [], []
            for t in r["trades"]:
                need = (t.get("contract") or {}).get("cheapest_ok")
                (big if (isinstance(bal, (int, float)) and need and need > bal) else fits).append(t)
            if fits:
                for t in fits:
                    with st.container(key=f"stk_trade_{t['symbol']}"):
                        st.markdown(stock_card(t), unsafe_allow_html=True)
                        ask.button("trade", f"trade_{t['symbol']}", t["symbol"], t, "stocks")
            elif r["trades"]:
                st.markdown(f'<div class="sec-empty">None you can buy with your balance (₹{bal:,.0f}) right now.</div>',
                            unsafe_allow_html=True)
            if big:
                rows = "".join(
                    f'<li><b>{escape(t["symbol"])}</b> {"buy call" if t["action"] == "BUY" else "buy put"} · '
                    f'{escape(t.get("strength") or "")} · cheapest usable option ₹{t["contract"]["cheapest_ok"]:,.0f}</li>'
                    for t in big)
                st.markdown(f'<div class="stk too-big" style="--tone:var(--line)"><p class="sec-note" style="margin:0 0 4px">'
                            f'<b>Too big for your balance (₹{bal:,.0f})</b>: the cheapest option that still follows the stock '
                            f'costs more than you have. Listed so you know they exist; add funds to trade them.</p>'
                            f'<ul class="sec-note" style="margin:0;padding-left:1.1rem">{rows}</ul></div>',
                            unsafe_allow_html=True)
            if not r["trades"]:
                st.markdown('<div class="sec-empty">None right now. When a stock in the news also moves that way on the '
                            "chart, it shows here.</div>", unsafe_allow_html=True)
        with right:
            st.markdown('<div class="sec-h">In the news, chart not confirming (early ones first)</div>', unsafe_allow_html=True)
            if r["watch"]:
                for t in r["watch"][:8]:
                    with st.container(key=f"stk_watch_{t['symbol']}"):
                        st.markdown(stock_card(t), unsafe_allow_html=True)
                        ask.button("trade", f"watch_{t['symbol']}", t["symbol"], t, "stocks")
            else:
                st.markdown('<div class="sec-empty">No F&amp;O stock named in today\'s headlines.</div>', unsafe_allow_html=True)
            st.markdown('<div class="sec-h">Biggest moves since the open</div>', unsafe_allow_html=True)
            rows = "".join(f'<li><b>{escape(m["symbol"])}</b> {_pct(m["from_open"])} <span class="tm">₹{fmt(m["ltp"])}'
                           f'{" · in the news" if m["headlines"] else ""}</span></li>' for m in r["movers"])
            st.markdown(f'<div class="stk" style="--tone:var(--line)"><ul>{rows}</ul></div>', unsafe_allow_html=True)
    _head()
    _pos()
    _live()


def prefetch(provider):
    """Keep the Commodities and Stocks reads warm while you're on Index F&O (background, shared)."""
    from data_provider import now_ist
    now = now_ist()
    mcx = markets.mcx_open(now)
    nse = now.weekday() < 5 and (9, 15) <= (now.hour, now.minute) < (15, 45)
    for key in markets.COMMODITIES:
        _bg(f"cmd_{key}", lambda key=key: markets.commodity(provider, key, now_ist()), max_age=55 if mcx else 900)
    _bg("stocks", lambda: markets.stocks(provider, now_ist()), max_age=55 if nse else 900)


# ============================================================
# Alerts: a new Commodities / Stocks trade -> toast, sound, desktop notification and a bell entry
# ============================================================

def _alert(text, urgent=False):
    import time as _t
    from ui_theme import alert_script, SECTION_CHIME
    log = st.session_state.setdefault("alert_log", [])
    log.insert(0, (_t.strftime("%H:%M:%S"), text))
    del log[20:]
    st.toast(text, icon=":material/notifications_active:", duration="long")
    st.html(alert_script(text, urgent=urgent, nonce=_t.time(), sound=SECTION_CHIME), unsafe_allow_javascript=True)


def portfolio_box(provider):
    """All open positions together: P&L, loss if every stop hits, stops not placed, which way the book leans."""
    import portfolio
    from data_provider import now_ist
    s = _bg("portfolio", lambda: portfolio.summary(provider, now_ist()), max_age=10)
    if not s or not s.get("n"):
        st.markdown('<div class="pf-empty"></div>', unsafe_allow_html=True)   # same element count every run
        return

    def rs(v, colour=True):
        txt = f'{"+" if v >= 0 else "−"}₹{abs(v):,.0f}'
        if not colour or abs(v) < 1:
            return txt
        return f'<b style="color:var(--{"call" if v > 0 else "put"})">{txt}</b>'
    parts = [f'<b>All your open positions</b> (stocks, index, MCX): {s["n"]} · P&amp;L now {rs(s["pnl"])}',
             (f'If every stop is hit: {rs(s["risk_trade"])} on these trades ({rs(s["risk_here"])} from here), before charges'
              if s["risk_trade"] < 0 else
              f'If every stop is hit: you\'d {"end about even" if s["risk_trade"] < 1 else "still keep " + rs(s["risk_trade"])} on these trades (giving back '
              f'{rs(-s["risk_here"], colour=False).lstrip("+")} of the open gain), before charges')]
    if s.get("no_stop"):
        parts.append(f'<span style="color:var(--wait)">No Groww stop-loss on {s["no_stop"]} of {s["n"]}</span>')
    lines = [" · ".join(parts[:1]), parts[1] + (" · " + parts[2] if len(parts) > 2 else "") + "."]
    if s.get("estimated"):
        lines.append(f'Index options without a Groww stop-loss are counted at {s.get("est_pct") or 25}% below your price '
                     f'(an estimate; their cards are on the Index F&amp;O tab).')
    lean = portfolio.lean_note(s)
    if lean:
        lines.append(f'<span style="color:var(--wait)"><b>One-way book:</b> {escape(lean)}</span>')
    # Own class names (not .stk / .sec-note): the Index tab hides stale Stocks-tab parts at once, which made
    # this box blink there on every refresh
    st.markdown('<div class="pfbox" style="border:1px solid var(--line);border-radius:14px;padding:.7rem 1rem;'
                'margin:0 0 .7rem">' + "".join(f'<p class="pf-note" style="margin:2px 0;color:var(--muted);'
                                               f'font-size:.86rem">{x}</p>' for x in lines) + "</div>",
                unsafe_allow_html=True)


POS_EVERY = 2       # seconds between position checks on Commodities / Stocks


def _pos_every():
    """Every second while Groww's live price stream is up (prices then cost no Groww call), else POS_EVERY."""
    import live_feed
    return 1 if live_feed.alive() else POS_EVERY


def _my_positions(provider, kind, fast=False):
    """'Your positions' on this tab: live P&L, stop, targets and a Hold / Exit verdict; alerts when it changes.
    fast: read now (a few small Groww calls, its own section every 2 s); else the last background read."""
    from data_provider import now_ist
    from ui_theme import VERDICT_STYLE, VERDICT_SHORT, VERDICT_HELP
    if fast:
        try:
            r = my_positions.read(provider, kind, now_ist())
            st.session_state[f"mypos_last_{kind}"] = r
        except Exception:
            r = st.session_state.get(f"mypos_last_{kind}")      # a failed read keeps the last good one
    else:
        r = _bg(f"mypos_{kind}", lambda: my_positions.read(provider, kind, now_ist()), max_age=4)
    if not r:
        return
    pos = r.get("positions") or []
    if r.get("error") and not pos:
        st.markdown(f'<p class="sec-note">{escape(r["error"])}</p>', unsafe_allow_html=True)
        return
    if not pos:
        return
    seen = st.session_state.setdefault("mypos_verdicts", {})
    for p in pos:
        k = p["trading_symbol"]
        if p.get("verdict") and seen.get(k) != p["verdict"]:
            if seen.get(k) is not None or p["verdict"] != "HOLD":
                word = VERDICT_STYLE.get(p["verdict"], ("Hold", ""))[0]
                _alert(f"Your {k}: {word}. {p.get('why', '')}", urgent=p["verdict"] in ("EXIT", "BOOK_PROFIT"))
            seen[k] = p["verdict"]
    be_seen = st.session_state.setdefault("mypos_be", {})
    for p in pos:
        k, on = p["trading_symbol"], bool(p.get("be_trig"))
        if on and not be_seen.get(k):
            _alert(f"Your {k} is up {p.get('pnl_pct', 0):.0f}%: lock it at no loss. Groww stop-loss: Sell SL, "
                   f"trigger ₹{p['be_trig']:,.2f}, while the price is above it.")
        be_seen[k] = on
    st.markdown('<div class="sec-h">Your positions</div>', unsafe_allow_html=True)
    st.markdown(__import__("ui_theme").LOSS_LIMIT_CSS + __import__("ui_theme").loss_limit_banner(
        day_pnl(provider), config.DAILY_LOSS_LIMIT), unsafe_allow_html=True)
    portfolio_box(provider)
    import stop_review
    st.markdown(f'<p class="sec-note" style="margin:0 0 .5rem">{escape(stop_review.line())}</p>', unsafe_allow_html=True)
    # A card for a position that has just closed can linger from an earlier draw (a re-draw can be cut short by
    # the next one every 2 s): hide any position card that isn't one of the current positions
    keep = "".join(f":not(.st-key-pos_card_{kind}_{p['trading_symbol']})" for p in pos)
    st.markdown(f'<style>[class*="st-key-pos_card_{kind}_"]{keep}{{display:none !important}}</style>',
                unsafe_allow_html=True)
    cols = st.columns(2, gap="medium")
    for i, p in enumerate(pos):
        v = p.get("verdict") or "HOLD"
        word, tone = VERDICT_STYLE.get(v, ("Hold", "var(--muted)"))
        pnl = p.get("pnl")
        pc = "var(--call)" if (pnl or 0) > 0 else "var(--put)" if (pnl or 0) < 0 else "var(--muted)"
        qty = p["quantity"]
        name = p["trading_symbol"] if p["type"] == "EQ" else (
            f'{p["underlying"]} {float(p.get("strike") or 0):g} {p["type"]}' if p["type"] in ("CE", "PE") else f'{p["underlying"]} FUT')
        meta = " ".join(x for x in [("expires " + p["expiry"]) if p.get("expiry") else "", str(p.get("product") or ""),
                                    p["trading_symbol"] if p["type"] != "EQ" else ""] if x)
        lvl = ""
        if p.get("stop") is not None:
            un = escape(p["underlying"])
            gt, lt = (">", "<") if p["side"] > 0 else ("<", ">")
            pr = p.get("prem") or {}
            sign = 1 if qty > 0 else -1
            t1n = f'Target 1{" (reached)" if p.get("t1_hit") else ""}'
            if pr.get("stop") is not None and pr.get("t1") is not None and p.get("avg"):
                # Options: the levels in your option's own price (vs your buy price), the share level under it
                def cell(label, k, cmp_, level):
                    v = pr.get(k)
                    ch = (v / p["avg"] - 1) * 100 * sign
                    col = "var(--call)" if ch > 0 else "var(--put)" if ch < 0 else "var(--muted)"
                    return (f'<div><small>{label} (premium)</small><strong>₹{fmt(v)} '
                            f'<span style="color:{col};font-size:.8rem">({ch:+.0f}%)</span></strong>'
                            f'<small style="margin-top:2px">when {un} {cmp_} {fmt(level)}</small></div>')
                stop_cell = cell("Stop-loss", "stop", lt, p["stop"])
                ps = p.get("pstop")
                if ps and ((qty > 0 and ps >= pr["stop"]) or (qty < 0 and ps <= pr["stop"])):
                    # The premium stop comes first: it's the headline, the share-price stop goes under it
                    ch = (ps / p["avg"] - 1) * 100 * sign
                    col = "var(--call)" if ch > 0 else "var(--put)" if ch < 0 else "var(--muted)"
                    stop_cell = (f'<div><small>Stop-loss (premium)</small><strong>₹{fmt(ps)} '
                                 f'<span style="color:{col};font-size:.8rem">({ch:+.0f}%)</span></strong>'
                                 f'<small style="margin-top:2px">{escape(p.get("pstop_why", "") or "premium stop")}</small>'
                                 f'<small style="margin-top:2px;color:var(--muted)">or when {un} {lt} {fmt(p["stop"])} '
                                 f'(premium about ₹{fmt(pr["stop"])}), whichever first</small></div>')
                elif ps:
                    stop_cell = stop_cell[:-len("</div>")] + (
                        f'<small style="margin-top:2px;color:var(--put)">or premium ₹{fmt(p["pstop"])} '
                        + (f'(−{p["pstop_pct"]}%' if p["pstop_pct"] > 0 else f'(+{-p["pstop_pct"]}%')
                        + (f', {escape(p.get("pstop_why", ""))}' if p.get("pstop_why") else "")
                        + '), whichever first</small></div>')
                lvl = ('<div class="row">' + stop_cell + cell(t1n, "t1", gt, p["t1"])
                       + cell("Target 2", "target", gt, p["target"])
                       + f'<div><small>{un} now</small><strong>{fmt(p["u"])}</strong></div></div>')
            else:
                lvl = ('<div class="row">'
                       f'<div><small>Stop</small><strong>{un} {lt} {fmt(p["stop"])}</strong></div>'
                       f'<div><small>{t1n}</small><strong>{un} {gt} {fmt(p["t1"])}</strong></div>'
                       f'<div><small>Target 2</small><strong>{un} {gt} {fmt(p["target"])}</strong></div>'
                       f'<div><small>{un} now</small><strong>{fmt(p["u"])}</strong></div></div>')
        body = (f'<div class="pos mine" style="--tone:{tone}">'
                f'<div class="head"><span class="name">{escape(name)}</span><span class="vbox">'
                f'<span class="verdict" title="{escape(VERDICT_HELP.get(v, ""))}">{word}</span>'
                f'<em class="vmean">{escape(VERDICT_SHORT.get(v, ""))}</em>'
                + (f'<span class="deadline">Out by {p["deadline"]} today · {escape(p.get("ahead", ""))}</span>' if p.get("deadline") else "")
                + '</span></div>'
                f'<div class="meta">{escape(meta)}</div>'
                '<div class="row">'
                f'<div><small>{"Bought" if qty > 0 else "Sold"}</small><strong>{abs(qty):,.0f}</strong></div>'
                f'<div><small>Your price</small><strong>₹{fmt(p["avg"])}</strong></div>'
                f'<div><small>Now</small><strong>{"₹" + fmt(p["ltp"]) if p.get("ltp") else "–"}</strong></div>'
                f'<div><small>P&amp;L</small><strong style="color:{pc}">'
                + (f'{"+" if pnl >= 0 else "−"}₹{abs(pnl):,.0f} ({p["pnl_pct"]:+.1f}%)' if pnl is not None else "–")
                + '</strong></div></div>' + lvl
                + f'<p class="sec-note" style="margin:6px 0 0"><b style="color:{tone}">{word}:</b> {escape(p.get("why", ""))}</p>'
                + (f'<p class="sec-note" style="margin:6px 0 0;color:var(--wait)"><b>Expiry day:</b> {escape(p["exp_rule"])}</p>'
                   if p.get("exp_rule") else "")
                + (f'<p class="sec-note" style="margin:6px 0 0;color:var(--wait)"><b>Out of reach:</b> {escape(p["reach"])}</p>'
                   if p.get("reach") else "")
                + (f'<p class="sec-note" style="margin:6px 0 0;color:var(--wait)"><b>{"Expiry today" if "today" in p.get("ahead", "") else "Before " + escape(p.get("ahead", "the cut-off").replace(" ahead", ""))}:</b> no need to exit this minute, '
                   f'but be out by {p.get("deadline") or "the cut-off"} today. {escape(p["decay"])}</p>'
                   if p.get("decay") else "")
                + (f'<p class="sec-note" style="margin:4px 0 0;font-size:.76rem">{escape(p["ref_note"])} '
                   + ("Premiums are estimates from the option's current price (Black-Scholes, today's implied volatility).</p>" if p.get("prem") else "</p>") if p.get("ref_note") else "")
                + _breakeven_line(p)
                + _groww_stop_line(p)
                + '<p class="sec-note" style="margin:4px 0 0;font-size:.76rem">Exit or set a stop-loss in the Groww app.</p></div>')
        with cols[i % 2]:
            with st.container(key=f"pos_card_{kind}_{p['trading_symbol']}"):
                st.markdown(body, unsafe_allow_html=True)
                ask.button("position", f"pos_{p['trading_symbol']}", name, p, kind)


def _current_trades():
    """{key: message} for every trade the Commodities and Stocks reads suggest right now."""
    j = _jobs()
    out = {}
    for key in markets.COMMODITIES:
        c = (j["res"].get(f"cmd_{key}") or (0, None))[1] or {}
        if c.get("action") in ("BUY_CALL", "BUY_PUT"):
            word = "buy call" if c["action"] == "BUY_CALL" else "buy put"
            out[f"cmd|{key}|{c['action']}"] = (f"{c['name']}: {word} (news and chart agree), {c['contract']} "
                                               f"at ₹{fmt(c['ltp'])}, stop ₹{fmt(c['stop'])}.")
    r = (j["res"].get("stocks") or (0, None))[1] or {}
    bal = (j["res"].get("balance") or (0, None))[1]
    for t in r.get("trades") or []:
        need = (t.get("contract") or {}).get("cheapest_ok")
        if isinstance(bal, (int, float)) and need and need > bal:
            continue          # no alert for a trade you can't buy with your balance
        out[f"stk|{t['symbol']}|{t['action']}"] = (("Moving now (was on the early list): " if t.get("was_early") else "")
                                                   + f"{t['symbol']}: {'Buy call / buy' if t['action'] == 'BUY' else 'Buy put / sell'} intraday "
                                                   f"at ₹{fmt(t['ltp'])}, stop ₹{fmt(t['stop'])}, target ₹{fmt(t['target'])}.")
    for b in r.get("breakouts") or []:
        out[f"brk|{b['symbol']}|{b['side']}"] = (
            f"Breakout: {b['symbol']} {'above' if b['side'] > 0 else 'below'} its opening range "
            f"(₹{fmt(b['level'])}) at {b['at']}, news {'up' if b['side'] > 0 else 'down'}. "
            f"Entry ~₹{fmt(b['price_at'])}, stop ₹{fmt(b['stop'])}, target ₹{fmt(b['target'])}.")
    return out


def day_pnl(provider=None):
    """Today's F&O P&L (Groww's Overall P&L) from the last positions read, or None."""
    try:
        prov = provider or st.session_state.get("_provider_ref")
        return prov.fno_pnl_today() if prov is not None else None
    except Exception:
        return None


def limit_hit(provider=None):
    p = day_pnl(provider)
    return bool(p and isinstance(p.get("total"), (int, float)) and p["total"] <= -config.DAILY_LOSS_LIMIT)


def alert_new_trades(provider=None):
    """Alert once for each new Commodities / Stocks trade (call it on every page refresh)."""
    import time as _t
    day = _t.strftime("%Y-%m-%d")
    seen = st.session_state.get("sec_seen")
    if not seen or seen.get("day") != day:
        seen = st.session_state["sec_seen"] = {"day": day, "keys": set(), "primed": set()}
    now = _current_trades()
    j = _jobs()
    for part, keys in (("cmd", [f"cmd_{k}" for k in markets.COMMODITIES]), ("stk", ["stocks"])):
        if part in seen["primed"] or not all(k in j["res"] for k in keys):
            continue
        # First full read of the day on this screen: one summary instead of a burst of alerts
        seen["primed"].add(part)
        mine = [m for k, m in now.items() if k.startswith(part)]
        seen["keys"].update(k for k in now if k.startswith(part))
        if mine:
            what = "Commodities" if part == "cmd" else "Stocks"
            _alert(f"{what}: {len(mine)} trade{'s' if len(mine) > 1 else ''} now. " + " ".join(mine[:2])
                   + (" …" if len(mine) > 2 else ""))
    hit = limit_hit(provider)
    if hit and not seen.get("limit_told"):
        seen["limit_told"] = True
        _alert(f"Daily loss limit reached (₹{config.DAILY_LOSS_LIMIT:,.0f}): stop for today. New-trade alerts are "
               "paused; manage what's open.", urgent=True)
    for k, msg in now.items():
        part = k.split("|")[0]
        if part in seen["primed"] and k not in seen["keys"]:
            seen["keys"].add(k)
            if not hit:
                _alert("New: " + msg, urgent=True)
