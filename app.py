"""
NIFTY / BANKNIFTY Market Intelligence Dashboard

    - CALL / PUT / NO-TRADE suggestion (rule-based, options_advisor.py)
    - Multi-timeframe technical analysis (1h / 15m / 5m)
    - Option-chain context (PCR, OI walls, suggested strike)
    - Backtest results
    - AI explanation of the already-computed analysis

The AI explains the deterministic analysis. It never generates the signal.

Run:  streamlit run app.py
"""

import hmac
from datetime import timedelta
import os
import time

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

import alerts
import laptop_power
import config
import llm
import ui_theme as ui
from data_provider import get_provider, now_ist
from engine import run_live_analysis

load_dotenv()


# ============================================================
# PAGE
# ============================================================

st.set_page_config(
    page_title="Trading Agent",  # iPhone uses the first letter if no icon is found
    page_icon="static/apple-touch-icon.png",
    layout="wide",
)

# Home-screen icon for "Add to Home Screen" on iPhone/Android. Streamlit has no
# setting for it, so a small script adds the <link> tags to the page head.
st.html(
    """
    <script>
    (() => {
        const doc = document;
        if (doc.querySelector('link[rel="apple-touch-icon"]')) return;
        const add = (tag, attrs) => {
            const el = doc.createElement(tag);
            Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
            doc.head.appendChild(el);
        };
        add("link", {rel: "apple-touch-icon", href: "app/static/apple-touch-icon.png"});
        add("link", {rel: "icon", type: "image/png", sizes: "180x180", href: "app/static/apple-touch-icon.png"});
        add("meta", {name: "apple-mobile-web-app-title", content: "Trading"});
    })();
    </script>
    """,
    unsafe_allow_javascript=True,
)

st.markdown(ui.CSS, unsafe_allow_html=True)


# ============================================================
# PASSWORD (set APP_PASSWORD in .env; required when opened from outside home)
# ============================================================

def require_password():
    expected = os.getenv("APP_PASSWORD", "").strip()
    if not expected or st.session_state.get("signed_in"):
        return

    st.markdown(ui.brand(config.DATA_MODE), unsafe_allow_html=True)

    locked_until = st.session_state.get("locked_until", 0)
    if time.time() < locked_until:
        st.error(f"Too many wrong tries. Try again in {int(locked_until - time.time())} seconds.")
        st.stop()

    with st.form("sign_in"):
        entered = st.text_input("Password", type="password")
        ok = st.form_submit_button("Open dashboard", width="stretch")

    if ok:
        if hmac.compare_digest(entered.encode(), expected.encode()):
            st.session_state["signed_in"] = True
            st.session_state.pop("failed_tries", None)
            st.rerun()
        tries = st.session_state.get("failed_tries", 0) + 1
        st.session_state["failed_tries"] = tries
        if tries >= 5:
            st.session_state["locked_until"] = time.time() + 60
            st.session_state["failed_tries"] = 0
        st.error("Wrong password.")
    st.stop()


require_password()


# ============================================================
# DATA PROVIDER (created once per session; Groww login happens here)
# ============================================================

def groww_shortcuts(where=st, heading=True):
    """Buttons that open the Groww pages needed for keys and the plan."""
    if heading:
        where.markdown("**Groww shortcuts**")
    for label, url in config.GROWW_LINKS.items():
        where.link_button(label, url, width="stretch")


@st.cache_resource(show_spinner="Connecting to data source...")
def load_provider(mode):
    return get_provider(mode)


try:
    provider = load_provider(config.DATA_MODE)
except Exception as exc:
    st.error(f"Could not start the {config.DATA_MODE} data provider: {exc}")
    st.info(
        "If login failed, open API keys, generate a new TOTP key and put the long token in "
        "GROWW_TOTP_KEY and the code under the QR in GROWW_TOTP_SECRET (.env), then restart. "
        "If it says Access forbidden, check your plan. "
        "To test without Groww, set DATA_MODE=dummy."
    )
    groww_shortcuts(heading=False)
    st.stop()


# ============================================================
# SIDEBAR (rarely needed: Groww shortcuts)
# ============================================================

groww_shortcuts(st.sidebar)
st.sidebar.caption(
    "With TOTP login a fresh access token is made on every start, so you only need "
    "these pages if the plan lapses or you replace your key."
)


# ============================================================
# INDEX PICKER + REFRESH (in the page, so it works on a phone)
# ============================================================

st.markdown(ui.brand(provider.name), unsafe_allow_html=True)

pick, again = st.columns([3, 1], vertical_alignment="bottom")

with pick:
    symbol = st.segmented_control(
        "Index",
        list(config.SYMBOLS),
        default=list(config.SYMBOLS)[0],
        label_visibility="collapsed",
        width="stretch",
    ) or list(config.SYMBOLS)[0]

with again:
    refresh = st.button("Refresh", icon=":material/refresh:", width="stretch")

auto_col, sound_col = st.columns([1, 2], vertical_alignment="center")
with auto_col:
    auto = st.toggle(
        f"Auto-refresh every {config.AUTO_REFRESH_SECONDS}s",
        value=True,
        key="auto_refresh",
        help="Re-reads the market automatically and alerts you when a signal or the day trend changes.",
    )
with sound_col:
    st.html(ui.ENABLE_ALERTS, unsafe_allow_javascript=True)

STYLES = {"Scalp": "scalp", "Up to 30 min": "swing30", "BTST": "btst"}
cache_key = f"analysis_{symbol}"


def fetch(force=False):
    """Run the analysis if forced or the cached one is older than the refresh interval."""
    stamp_key = f"fetched_{symbol}"
    age = time.time() - st.session_state.get(stamp_key, 0)
    if not force and cache_key in st.session_state and age < config.AUTO_REFRESH_SECONDS - 5:
        return st.session_state[cache_key]

    try:
        result = run_live_analysis(provider, symbol)
    except Exception as exc:
        if cache_key in st.session_state:  # keep showing the last good read
            st.warning(f"Couldn't refresh just now ({exc}); showing the previous read.")
            return st.session_state[cache_key]
        st.error(f"Analysis failed: {exc}")
        if "forbidden" in str(exc).lower() or "login" in str(exc).lower():
            st.info("This usually means the Groww plan lapsed or the TOTP key changed.")
            groww_shortcuts(heading=False)
        st.stop()

    # Alerts: compare with the previous read of this index
    snap_key = f"snap_{symbol}"
    messages = alerts.changes(symbol, st.session_state.get(snap_key), alerts.snapshot(result))
    st.session_state[snap_key] = alerts.snapshot(result)
    if messages:
        log = st.session_state.setdefault("alert_log", [])
        stamp = f"{result['asof']:%H:%M}"
        for m in messages:
            log.insert(0, (stamp, m))
        del log[20:]
        st.session_state["pending_alerts"] = messages

    st.session_state[cache_key] = result
    st.session_state[stamp_key] = time.time()
    st.session_state.pop(f"ai_{symbol}", None)
    return result


# ============================================================
# THE LIVE PART (re-runs on its own when auto-refresh is on)
# ============================================================

@st.fragment(run_every=config.AUTO_REFRESH_SECONDS if auto else None)
def live_view(force):
    result = fetch(force)
    overall = result["overall"]
    timeframe_analysis = result["timeframes"]

    pending = st.session_state.pop("pending_alerts", None)
    if pending:
        urgent = any(w in m for m in pending for w in ("STOP", "TARGET", "Exit", "EXIT", "exiting", "turned"))
        for m in pending:
            st.toast(m, icon=":material/notifications_active:", duration="long")
        st.html(
            ui.alert_script(" | ".join(pending), urgent=urgent, nonce=time.time()),
            unsafe_allow_javascript=True,
        )

    asof = result["asof"]
    market_open = (
        provider.uses_real_clock
        and asof.weekday() < 5
        and config.MARKET_OPEN <= f"{asof:%H:%M}" < config.MARKET_CLOSE
    )
    st.markdown(
        ui.asof_line(asof, result.get("last_candle"), result.get("chart_last"), result.get("chart_interval"), market_open),
        unsafe_allow_html=True,
    )

    log = st.session_state.get("alert_log")
    if log:
        with st.expander(f"Alerts today ({len(log)})", icon=":material/notifications:"):
            for stamp, m in log:
                st.write(f"**{stamp}** {m}")

    off_at = laptop_power.status(now_ist())
    if off_at:
        mins = int((off_at - now_ist()).total_seconds() // 60)
        st.warning(f"Laptop shuts down at {off_at:%H:%M} (in {max(mins, 0)} min). Cancel it under *Laptop* at the bottom.", icon=":material/power_settings_new:")
        warned = st.session_state.setdefault("shutdown_warned", set())
        if mins <= 5 and off_at.isoformat() not in warned:
            warned.add(off_at.isoformat())
            st.toast(f"Laptop shuts down at {off_at:%H:%M}, in {max(mins, 0)} min.", icon=":material/power_settings_new:", duration="long")
            st.html(ui.alert_script(f"Laptop shuts down at {off_at:%H:%M}", urgent=True, nonce=time.time()), unsafe_allow_javascript=True)

    st.markdown(ui.positions_cards(symbol, result.get("positions"), result.get("positions_error")), unsafe_allow_html=True)
    st.markdown(ui.day_trend(symbol, overall, result.get("day_stats"), timeframe_analysis, result.get("long_term")), unsafe_allow_html=True)

    style_label = st.segmented_control(
        "Trade style",
        list(STYLES),
        default="Scalp",
        key="trade_style",
        label_visibility="collapsed",
        width="stretch",
    ) or "Scalp"
    rec = result.get("styles", {}).get(STYLES[style_label]) or result["recommendation"]

    st.markdown(ui.signal_card(symbol, rec, result.get("session_closes") or [], result.get("day_stats")), unsafe_allow_html=True)
    st.markdown(ui.levels_card(symbol, result.get("levels_to_watch")), unsafe_allow_html=True)
    st.markdown(ui.tickets(rec), unsafe_allow_html=True)
    st.markdown(ui.reasons(rec), unsafe_allow_html=True)

    st.markdown('<div class="section-title">Trend by timeframe</div>', unsafe_allow_html=True)
    st.markdown(ui.timeframe_tiles(timeframe_analysis), unsafe_allow_html=True)


live_view(refresh)

# The sections below use the latest read (they update on the next full page run).
result = st.session_state[cache_key]
overall = result["overall"]
timeframe_analysis = result["timeframes"]
rec = result.get("styles", {}).get(STYLES[st.session_state.get("trade_style") or "Scalp"]) or result["recommendation"]


# ============================================================
# TRADE ASSISTANT (chat)
# ============================================================

st.markdown('<div class="section-title">Ask the assistant</div>', unsafe_allow_html=True)

assistant = llm.provider_name()
history = st.session_state.setdefault("chat_history", [])

if not assistant:
    st.caption(
        "Add ANTHROPIC_API_KEY (Claude) or OPENAI_API_KEY to your .env file and restart "
        "to chat about the current signals."
    )
else:
    st.caption(
        f"{assistant} sees the rules' latest analysis for "
        + " and ".join(k.removeprefix("analysis_") for k in st.session_state if k.startswith("analysis_"))
        + ". Switch index above to add the other one. It explains and compares; the decision is yours."
    )

    chat_box = st.container()

    with chat_box:
        for msg in history:
            with st.chat_message(msg["role"], avatar=":material/person:" if msg["role"] == "user" else ":material/insights:"):
                st.markdown(msg["content"])

    suggestions = [
        "Should I take this trade?",
        "Nearest or next expiry?",
        "NIFTY or BANKNIFTY today?",
        "What would change the signal?",
    ]
    picked = st.pills("Quick questions", suggestions, label_visibility="collapsed", key=f"pill_{len(history)}")
    # Inside a container the input sits here in the page instead of being pinned
    # to the bottom (which also made the page open scrolled down).
    with st.container():
        typed = st.chat_input("Ask about today's trade")
    question = typed or picked

    if question and assistant:
        history.append({"role": "user", "content": question})
        contexts = [
            llm.analysis_context(st.session_state[k])
            for k in st.session_state if k.startswith("analysis_")
        ]
        with chat_box:
            with st.chat_message("user", avatar=":material/person:"):
                st.markdown(question)
            with st.chat_message("assistant", avatar=":material/insights:"):
                with st.spinner("Thinking..."):
                    try:
                        answer = llm.chat(llm.assistant_system_prompt(contexts), history[-12:])
                    except Exception as exc:
                        answer = f"Couldn't reach {assistant}: {exc}"
                st.markdown(answer)
        history.append({"role": "assistant", "content": answer})

    if history and st.button("Clear chat", icon=":material/delete_sweep:"):
        st.session_state["chat_history"] = []
        st.rerun()


# ============================================================
# DETAILS (collapsed)
# ============================================================

summary = rec.get("chain_summary")

with st.expander("Option chain", icon=":material/table_rows:"):
    if summary:
        if summary["source"] == "synthetic":
            st.caption("Synthetic chain generated for testing. Not real market data.")
        o1, o2, o3 = st.columns(3)
        o1.metric("Expiry", ui.short_date(summary["expiry"]))
        o2.metric("Put/call ratio", summary["pcr"] if summary["pcr"] is not None else "–")
        o3.metric("ATM IV", f"{summary['atm_iv']}%" if summary["atm_iv"] is not None else "–")
        o4, o5 = st.columns(2)
        o4.metric("Heavy call OI (resistance)", f"{summary['call_oi_wall']:.0f}" if summary["call_oi_wall"] else "–")
        o5.metric("Heavy put OI (support)", f"{summary['put_oi_wall']:.0f}" if summary["put_oi_wall"] else "–")

        chain_rows = result["chain"]["rows"] if result.get("chain") else None
        if chain_rows is not None and not chain_rows.empty:
            atm = summary["atm_strike"]
            near = chain_rows.iloc[(chain_rows["strike"] - atm).abs().argsort()[:15]].sort_values("strike")
            st.dataframe(
                near[["ce_oi", "ce_ltp", "ce_delta", "strike", "pe_delta", "pe_ltp", "pe_oi"]].rename(columns={
                    "ce_oi": "Call OI", "ce_ltp": "Call ₹", "ce_delta": "Call Δ", "strike": "Strike",
                    "pe_delta": "Put Δ", "pe_ltp": "Put ₹", "pe_oi": "Put OI",
                }),
                width="stretch",
                hide_index=True,
            )
    elif result.get("chain_error"):
        st.write(f"Option chain unavailable: {result['chain_error']}")
    else:
        st.write("No option chain for this view.")

with st.expander("Full analysis", icon=":material/insights:"):
    a1, a2 = st.columns(2)
    a1.metric("Overall bias", ui.bias_words(overall.get("overall_bias"))[0])
    a2.metric("Weighted score", f"{overall.get('weighted_score', 0):.2f}")
    for label, key in [
        ("Market state", "market_state"),
        ("Timeframe agreement", "timeframe_agreement"),
        ("Higher-timeframe confirmation", "higher_timeframe_confirmation"),
        ("Structure agreement", "structure_agreement"),
        ("Momentum agreement", "momentum_agreement"),
        ("Trend strength", "overall_trend_strength"),
    ]:
        st.write(f"**{label}:** {str(overall.get(key, '–')).replace('_', ' ').capitalize()}")

    st.markdown("**Support and resistance**")
    for tf in ["1h", "15m", "5m"]:
        data = timeframe_analysis[tf]
        st.write(f"{tf}: support {ui.fmt(data.get('support'))}, resistance {ui.fmt(data.get('resistance'))}")

    st.markdown("**Evidence**")
    for evidence in overall.get("evidence", []):
        st.write(f"- {evidence}")


def generate_ai_explanation(result):
    """Plain-English walk-through of the rules' answer. The model never makes the call."""
    try:
        return llm.chat(
            llm.assistant_system_prompt([llm.analysis_context(result)]),
            [{"role": "user", "content": (
                "Explain this suggestion for a technical reader in under 200 words: the action and "
                "main reasons (or what blocked it), whether 1h/15m/5m agree, option-chain context, "
                "and the key risks. End with one line saying it's rule-based decision support."
            )}],
        )
    except Exception as exc:
        return f"Couldn't write the explanation: {exc}"


ai_key = f"ai_{symbol}"

with st.expander("Explain in plain English (AI)", icon=":material/auto_awesome:"):
    st.caption("The AI explains the rules' answer. It does not make the call.")
    if st.button("Write explanation", width="stretch"):
        with st.spinner("Writing..."):
            st.session_state[ai_key] = generate_ai_explanation(result)
    if ai_key in st.session_state:
        st.markdown(st.session_state[ai_key])


# ============================================================
# BACKTEST
# ============================================================

with st.expander("Backtest results", icon=":material/monitoring:"):
    st.caption(
        "Trades the index itself (call = long, put = short). Option time decay and IV "
        "are not simulated."
    )
    try:
        trades = pd.read_csv(f"{symbol}_backtest_trades.csv")
        equity = pd.read_csv(f"{symbol}_equity_curve.csv")

        total_trades = len(trades)
        winning_trades = int((trades["pnl"] > 0).sum()) if total_trades else 0
        win_rate = winning_trades / total_trades * 100 if total_trades else 0

        b1, b2, b3 = st.columns(3)
        b1.metric("Trades", total_trades)
        b2.metric("Win rate", f"{win_rate:.1f}%")
        b3.metric("Net (points)", f"{trades['pnl'].sum():,.2f}" if total_trades else "0.00")

        if not equity.empty:
            equity["timestamp"] = pd.to_datetime(equity["timestamp"])
            st.line_chart(equity.set_index("timestamp")["equity"], width="stretch", color="#3DDC97")

        st.dataframe(trades, width="stretch", hide_index=True)

    except FileNotFoundError:
        st.write("No backtest yet. Run `python backtester.py` on the laptop, then refresh.")


# ============================================================
# LAPTOP POWER (shut the home laptop down from the phone)
# ============================================================

with st.expander("Laptop", icon=":material/laptop_windows:"):
    if not laptop_power.supported():
        st.caption("Shutdown controls work only when the dashboard runs on the Windows laptop.")
    else:
        now = now_ist()
        scheduled = laptop_power.status(now)
        st.write(
            f"Shutdown scheduled for **{scheduled:%H:%M}**." if scheduled
            else "No shutdown scheduled. The dashboard and phone access stop when the laptop is off; switch it on again by hand."
        )

        four = now.replace(hour=16, minute=0, second=0, microsecond=0)
        c1, c2, c3 = st.columns(3)
        with c1:
            if st.button("Shut down at 4:00 PM", width="stretch", disabled=now >= four):
                ok, msg = laptop_power.schedule(four, now)
                (st.success if ok else st.error)(msg)
        with c2:
            if st.button("Shut down in 5 min", width="stretch"):
                ok, msg = laptop_power.schedule(now + timedelta(minutes=5), now)
                (st.success if ok else st.error)(msg)
        with c3:
            if st.button("Cancel shutdown", width="stretch", disabled=not scheduled):
                ok, msg = laptop_power.cancel()
                (st.success if ok else st.error)(msg)
        st.caption("You'll get a sound alert 5 minutes before (keep the dashboard open). Windows also shows a warning on the laptop.")


st.markdown(
    '<p class="fineprint">Decision support, not financial advice. Option buyers can lose the whole '
    "premium. Paper-trade and backtest on real data before acting on any suggestion.</p>",
    unsafe_allow_html=True,
)
