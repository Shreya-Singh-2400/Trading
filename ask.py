"""'Ask Claude' on a Commodities / Stocks card: a chat about that one trade or position, with the card's own
numbers, your other positions, the all-positions summary and your Groww balance loaded for it.

The model only talks the card through; it never places orders and never makes the signal."""
import json
import time

import streamlit as st

import config
import llm

RULES = """You are the trade assistant inside Shreya's personal F&O dashboard (Groww data, NSE stocks and MCX
commodities). She has pressed "Ask" on one card and wants a practical view on THAT trade or position.

The JSON below has:
- "card": everything the dashboard worked out for it (prices, the day's range, the suggested side, entry,
  stop, Target 1/2, grade and why, news headlines with the AI's labels: direction, strength, whether the
  news gives a reason or only reports the price, priced-in checks, the Late flag, the suggested option
  contract with its premium, lot and cost, the F&O ban flag; for a position: her quantity, buy price, live
  price, P&L, verdict, premium stop and why, premium at the stop and targets, Groww stop-loss placed or not)
- "your_positions": her other open positions on this tab; "all_positions": P&L across stocks, index, MCX,
  the result if every stop were hit, how many have no Groww stop-loss, and how many lean up vs down
- "balance": her Groww F&O option-buy balance in rupees (null if unknown)
- "now_ist" and "market": the time and whether the market is open, and the intraday cut-off

How to answer (this is how she likes it):
- Start with a direct answer in one line ("Not this one, mainly because of the size." / "Yes, hold, but lock
  the gain now."). Then a few numbered or bulleted reasons, each with the actual numbers from the data.
- Check, when relevant: cost of one lot vs her balance; time left before the cut-off (15:15 stocks, 23:00
  MCX); how far the price has already moved (Late, near the day's high/low, "don't chase" level); whether
  the news is a real cause or only a price report, and whether it actually drives this price (e.g. MCX
  natural gas follows US Henry Hub, not European gas news); whether the stop is wide enough for this
  instrument's normal swings; and whether the trade adds to a one-way book (all puts, all calls).
- For a position: say hold / book / exit with the exact Groww order to place: "Sell SL, trigger ₹X,
  limit ₹Y" with the limit a little below the trigger; a sell stop must be below the current price
  (Groww refuses it otherwise). In profit: suggest locking a no-loss or part-profit stop. Mention that a
  normal SL order lasts only the day and a GTT is needed to protect an overnight position.
- Give what would change your view (e.g. "a close above ₹2,250").
- Plain words only: never show the dashboard's internal codes (NO_TRADE, BUY_CALL, BUY_PUT, BOOK_PROFIT,
  CONSIDER_EXIT, TIGHTEN, HOLD, EXIT, WATCH). Say "No trade", "Buy call", "Buy put", "Book profit",
  "Consider exiting", "Tighten", "Hold", "Exit", "Caution".
- She buys options, never futures. For a commodity, talk about the suggested option (its premium x lot = the
  cost, and the premium at the stop = the loss if hit). If the card has no suggested option (e.g. No trade),
  say the cost would be one option lot (about premium x lot size) and don't discuss futures margin or exposure.
- Never invent prices, news or levels not in the data. If she asks about something it doesn't cover, say
  you can't see it from here.
- Short and scannable: about 200 words at most. Use ₹ and Indian number formatting.
- She decides; you never place orders. End with: "This isn't financial advice; the decision is yours."

Data:
"""

CODES = {"NO_TRADE": "No trade", "BUY_CALL": "Buy call", "BUY_PUT": "Buy put", "BOOK_PROFIT": "Book profit",
         "CONSIDER_EXIT": "Consider exiting", "TIGHTEN": "Tighten", "WATCH": "Caution"}


def _plain(text):
    """Any internal code that slips into an answer, in plain words."""
    for k, v in CODES.items():
        text = text.replace(k, v)
    return text


QUICK = {
    "trade": ["Shall I buy?", "Is the news strong enough?", "Where would my stop be?", "Is it too late?"],
    "position": ["Hold or exit?", "Where should my stop-loss be?", "Can I lock a profit?", "Hold overnight?"],
}


def _slim(d, limit=14000):
    """JSON-safe copy of a card's data, cut to a sensible size."""
    try:
        txt = json.dumps(d, default=str, separators=(",", ":"))
    except Exception:
        txt = str(d)
    return json.loads(txt) if len(txt) <= limit and txt.startswith("{") else {"text": txt[:limit]}


def button(kind, key, title, data, tab):
    """The small 'Ask Claude' button under a card. kind: 'trade' or 'position'."""
    if not llm.provider_name():
        return
    if st.button("Ask Claude", icon=":material/forum:", key=f"ask_{key}", type="tertiary",
                 help="Chat about this card: it sees the card's numbers, your positions and your balance"):
        st.session_state["ask"] = {"key": key, "title": title, "kind": kind, "tab": tab, "data": _slim(data)}
        st.rerun(scope="app")


def _context(a, provider):
    from data_provider import now_ist
    now = now_ist()
    tab = a["tab"]
    mine = (st.session_state.get(f"mypos_last_{tab}") or {}).get("positions") or []
    others = [{k: p.get(k) for k in ("trading_symbol", "quantity", "avg", "ltp", "pnl", "pnl_pct", "verdict",
                                       "pstop", "groww_stop")} for p in mine]
    try:
        import portfolio
        import sections
        pf = sections._bg("portfolio", lambda: portfolio.summary(provider, now_ist()), max_age=10)
    except Exception:
        pf = None
    bal = st.session_state.get("ask_balance")
    if not bal or time.time() - bal[0] > 60:
        try:
            bal = (time.time(), provider.get_balance())
        except Exception:
            bal = (time.time(), None)
        st.session_state["ask_balance"] = bal
    if tab == "stocks":
        open_ = now.weekday() < 5 and (9, 15) <= (now.hour, now.minute) < (15, 45)
        mkt = {"open": open_, "intraday_cutoff": "15:15", "close": "15:45 (F&O; shares 15:30)"}
    else:
        import markets
        mkt = {"open": markets.mcx_open(now), "intraday_cutoff": "23:00", "close": "23:30"}
    return {"card": a["data"], "your_positions": others, "all_positions": pf, "balance": bal[1],
            "now_ist": now.strftime("%a %d %b %Y %H:%M"), "market": mkt}


def _on_close():
    st.session_state.pop("ask", None)


def dialog(provider):
    """Call at the page's top level (outside the auto-refreshing parts), so the refreshes don't close it."""
    a = st.session_state.get("ask")
    if not a:
        return

    @st.dialog(f"Ask Claude: {a['title']}", width="large", on_dismiss=_on_close)
    def _box():
        hist = st.session_state.setdefault("ask_hist", {}).setdefault(a["key"], [])
        st.caption("Claude sees this card's numbers, your positions and your Groww balance. "
                   "It explains; it never places orders.")
        box = st.container()
        with box:
            for m in hist:
                with st.chat_message(m["role"], avatar=":material/person:" if m["role"] == "user" else ":material/insights:"):
                    st.markdown(llm.safe_markdown(m["content"]))
        picked = st.pills("Quick questions", QUICK.get(a["kind"], QUICK["trade"]), label_visibility="collapsed",
                          key=f"ask_pill_{a['key']}_{len(hist)}")
        typed = st.chat_input("Ask about this trade", key=f"ask_in_{a['key']}")
        q = typed or picked
        if q:
            hist.append({"role": "user", "content": q})
            system = RULES + json.dumps(_context(a, provider), default=str, separators=(",", ":"))
            with box:
                with st.chat_message("user", avatar=":material/person:"):
                    st.markdown(q)
                with st.chat_message("assistant", avatar=":material/insights:"):
                    try:
                        ans = st.write_stream(_plain(llm.safe_markdown(p)) for p in
                                              llm.chat_stream(system, hist[-10:], max_tokens=2000, model=config.ASK_MODEL))
                    except Exception as exc:
                        ans = f"Couldn't reach Claude: {exc}"
                        st.markdown(ans)
                    ans = _plain((ans if isinstance(ans, str) else "".join(map(str, ans))).replace("\\$", "$"))
            hist.append({"role": "assistant", "content": ans})
        with st.container(horizontal=True, gap="small"):
            if hist and st.button("Clear this chat", icon=":material/delete_sweep:", key=f"ask_clear_{a['key']}"):
                st.session_state["ask_hist"][a["key"]] = []
                st.rerun(scope="fragment")
            if st.button("Close", key=f"ask_close_{a['key']}"):
                _on_close()
                st.rerun()

    _box()
