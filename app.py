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

import os

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv

import config
from data_provider import get_provider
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
# setting for it, so add the <link> tags to the page head from a tiny iframe.
components.html(
    """
    <script>
    const doc = window.parent.document;
    const add = (tag, attrs) => {
        const el = doc.createElement(tag);
        Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
        doc.head.appendChild(el);
    };
    if (!doc.querySelector('link[rel="apple-touch-icon"]')) {
        add("link", {rel: "apple-touch-icon", href: "app/static/apple-touch-icon.png"});
        add("link", {rel: "icon", type: "image/png", sizes: "180x180", href: "app/static/apple-touch-icon.png"});
        add("meta", {name: "apple-mobile-web-app-title", content: "Trading"});
    }
    </script>
    """,
    height=0,
)

st.title("📈 NIFTY / BANKNIFTY Market Intelligence Agent")
st.caption("Multi-timeframe technical analysis with a rule-based CALL / PUT / NO-TRADE suggestion")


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
    st.error(f"Could not start the **{config.DATA_MODE}** data provider.\n\n{exc}")
    st.info(
        "If login failed: open **API keys**, generate a new TOTP key and put the long token in "
        "`GROWW_TOTP_KEY` and the code under the QR in `GROWW_TOTP_SECRET` (.env), then restart. "
        "If it says *Access forbidden*: check your **Plan / subscription**. "
        "Or set DATA_MODE=dummy to test without Groww."
    )
    groww_shortcuts(heading=False)
    st.stop()


# ============================================================
# SIDEBAR
# ============================================================

st.sidebar.header("Analysis Settings")

symbol = st.sidebar.selectbox("Select Index", list(config.SYMBOLS))

refresh = st.sidebar.button("🔄 Refresh Analysis", width="stretch")

if provider.name == "groww":
    st.sidebar.success("Data: Groww (live)")
else:
    st.sidebar.warning("Data: SYNTHETIC (dummy mode)")

st.sidebar.divider()
groww_shortcuts(st.sidebar)
st.sidebar.caption(
    "With TOTP login a fresh access token is made on every start, so you only need "
    "these pages if the plan lapses or you replace your key."
)


# ============================================================
# ANALYSIS (kept in session state so button clicks don't refetch)
# ============================================================

cache_key = f"analysis_{symbol}"

if refresh or cache_key not in st.session_state:
    with st.spinner(f"Analysing {symbol}..."):
        try:
            st.session_state[cache_key] = run_live_analysis(provider, symbol)
            st.session_state.pop(f"ai_{symbol}", None)
        except Exception as exc:
            st.error(f"Analysis failed: {exc}")
            if "forbidden" in str(exc).lower() or "login" in str(exc).lower():
                st.info("This usually means the Groww plan lapsed or the TOTP key changed.")
                groww_shortcuts(heading=False)
            st.stop()

result = st.session_state[cache_key]
overall = result["overall"]
timeframe_analysis = result["timeframes"]
rec = result["recommendation"]

st.caption(
    f"As of {result['asof']:%d %b %Y %H:%M} IST · last completed 5m candle: "
    f"{result['last_candle']} · data: {result['data_mode']}"
)


# ============================================================
# RECOMMENDATION
# ============================================================

st.header(f"🎯 {symbol}: What the rules say")

action_text = {
    "BUY_CALL": "BUY CALL (CE)",
    "BUY_PUT": "BUY PUT (PE)",
    "NO_TRADE": "NO TRADE",
}[rec["action"]]

box = {"BUY_CALL": st.success, "BUY_PUT": st.error, "NO_TRADE": st.warning}[rec["action"]]
if rec["action"] == "NO_TRADE":
    box(f"### {action_text}\nSetup score {rec['points']} points, but blocked or too weak (see below)")
else:
    box(f"### {action_text}\nConfidence: **{rec['confidence']}** ({rec['points']} points)")

contract = rec.get("contract")
next_contract = rec.get("next_contract")
expiry_alert = rec.get("expiry_alert")
levels = rec.get("levels")


def show_contract(c):
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Contract", f"{c['strike']:.0f} {c['side']}", f"exp {c['expiry']}", delta_color="off")
    c2.metric("Premium (LTP)", f"₹{c['ltp']}" if c["ltp"] is not None else "N/A")
    c3.metric("Delta", c["delta"] if c["delta"] is not None else "N/A")
    c4.metric("IV", f"{c['iv']}%" if c["iv"] is not None else "N/A")

    st.caption(f"Symbol: `{c['trading_symbol']}` · selected by {c['selection']}")

    if "approx_premium_stop" in c:
        st.write(
            f"**Approx. premium stop:** ₹{c['approx_premium_stop']} · "
            f"**approx. premium target:** ₹{c['approx_premium_target']}"
        )


if contract and expiry_alert:
    st.error(f"⚠️ **{expiry_alert['headline']}.** {expiry_alert['detail']}")
    st.markdown("**Nearest expiry (high risk)**")
    show_contract(contract)

    if next_contract:
        st.success(f"✅ **Buy next expiry for better chances.** {next_contract['why']}")
        st.markdown("**Next expiry (recommended)**")
        show_contract(next_contract)

    if "premium_note" in contract:
        st.caption(contract["premium_note"])

elif contract:
    show_contract(contract)
    if "premium_note" in contract:
        st.caption(contract["premium_note"])

if levels and rec["action"] != "NO_TRADE":
    l1, l2, l3, l4 = st.columns(4)
    l1.metric(f"{symbol} spot", f"{levels['spot']:,.2f}")
    l2.metric("Underlying stop", f"{levels['stop']:,.2f}")
    l3.metric("Underlying target", f"{levels['target']:,.2f}")
    l4.metric("15m ATR", f"{levels['atr_15m']:,.2f}")

col_a, col_b = st.columns(2)

with col_a:
    if rec["reasons"]:
        st.markdown("**Why**")
        for item in rec["reasons"]:
            st.write(f"✅ {item}")

with col_b:
    if rec["blockers"]:
        st.markdown("**Blocked by**")
        for item in rec["blockers"]:
            st.write(f"⛔ {item}")
    if rec["warnings"]:
        st.markdown("**Caution**")
        for item in rec["warnings"]:
            st.write(f"⚠️ {item}")


# ============================================================
# OPTION CHAIN CONTEXT
# ============================================================

summary = rec.get("chain_summary")

if summary:
    st.subheader("🧾 Option Chain Context")
    if summary["source"] == "synthetic":
        st.caption("Synthetic chain generated for testing (dummy mode). Not real market data.")

    o1, o2, o3, o4, o5 = st.columns(5)
    o1.metric("Expiry", summary["expiry"])
    o2.metric("PCR (OI)", summary["pcr"] if summary["pcr"] is not None else "N/A")
    o3.metric("Call OI wall", f"{summary['call_oi_wall']:.0f}" if summary["call_oi_wall"] else "N/A")
    o4.metric("Put OI wall", f"{summary['put_oi_wall']:.0f}" if summary["put_oi_wall"] else "N/A")
    o5.metric("ATM IV", f"{summary['atm_iv']}%" if summary["atm_iv"] is not None else "N/A")

    chain_rows = result["chain"]["rows"] if result.get("chain") else None
    if chain_rows is not None and not chain_rows.empty:
        with st.expander("Strikes near the money"):
            atm = summary["atm_strike"]
            near = chain_rows.iloc[(chain_rows["strike"] - atm).abs().argsort()[:15]].sort_values("strike")
            st.dataframe(
                near[["ce_oi", "ce_volume", "ce_ltp", "ce_delta", "strike", "pe_delta", "pe_ltp", "pe_volume", "pe_oi"]],
                width="stretch",
                hide_index=True,
            )
elif result.get("chain_error"):
    st.info(f"Option chain unavailable: {result['chain_error']}")


# ============================================================
# MARKET OVERVIEW
# ============================================================

st.divider()
st.header(f"{symbol} Market View")

m1, m2, m3, m4 = st.columns(4)
m1.metric("Overall Bias", overall.get("overall_bias", "N/A"))
m2.metric("Market State", overall.get("market_state", "N/A"))
m3.metric("Trend Strength", overall.get("overall_trend_strength", "N/A"))
m4.metric("Weighted Score", f"{overall.get('weighted_score', 0):.2f}")


st.subheader("⏱️ Multi-Timeframe Analysis")

for column, timeframe in zip(st.columns(3), ["1h", "15m", "5m"]):
    analysis = timeframe_analysis[timeframe]

    with column:
        st.markdown(f"### {timeframe}")
        st.metric("Bias", analysis.get("bias", "N/A"))
        st.write("**Trend:**", analysis.get("trend_strength", "N/A"))
        st.write("**Structure:**", analysis.get("structure", "N/A"))

        for label, key in [("Close", "close"), ("RSI", "rsi"), ("ADX", "adx"), ("ATR", "atr")]:
            value = analysis.get(key)
            st.write(f"**{label}:** {value:,.2f}" if isinstance(value, (int, float)) else f"**{label}:** N/A")

        st.write(f"**Support / Resistance:** {analysis.get('support')} / {analysis.get('resistance')}")


st.subheader("🧭 Market Structure & Confirmation")

s1, s2 = st.columns(2)

with s1:
    for label, key in [
        ("Timeframe Agreement", "timeframe_agreement"),
        ("Structure Agreement", "structure_agreement"),
        ("Momentum Agreement", "momentum_agreement"),
    ]:
        st.write(f"**{label}**")
        st.info(overall.get(key, "N/A"))

with s2:
    for label, key in [
        ("Higher-Timeframe Confirmation", "higher_timeframe_confirmation"),
        ("Overall Trend Strength", "overall_trend_strength"),
    ]:
        st.write(f"**{label}**")
        st.info(overall.get(key, "N/A"))


st.subheader("🔎 Analysis Evidence")

for evidence in overall.get("evidence", []):
    st.write(f"• {evidence}")


# ============================================================
# AI EXPLANATION
# ============================================================

def generate_ai_explanation(symbol, overall, timeframe_analysis, rec):
    """Ask the LLM to explain the already-computed analysis. It must not invent a signal."""

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return "AI explanation unavailable.\n\nAdd OPENAI_API_KEY to your .env file to enable this feature."

    try:
        from openai import OpenAI
    except ImportError:
        return "AI explanation unavailable: run `pip install openai`."

    payload = {
        "symbol": symbol,
        "recommendation": {
            k: rec.get(k) for k in
            ["action", "confidence", "points", "reasons", "blockers", "warnings", "levels", "contract", "chain_summary"]
        },
        "overall": {k: v for k, v in overall.items() if k != "timeframes"},
        "timeframes": {
            tf: {k: v for k, v in data.items() if k != "evidence"}
            for tf, data in timeframe_analysis.items()
        },
    }

    prompt = f"""
You are the explanation layer of a market intelligence system for NIFTY/BANKNIFTY options.

A deterministic rules engine has ALREADY produced the analysis and the
CALL / PUT / NO-TRADE suggestion below. Explain it; do not change it.

Do NOT:
- invent indicators, prices, strikes or signals
- override or second-guess the action
- claim certainty or promise profits
- give personalised financial advice

Cover, concisely, for a technical reader:
1. The suggested action and the main reasons (or what blocked a trade)
2. What 1h, 15m and 5m each say, and whether they agree
3. Momentum, structure and option-chain context (PCR, OI walls) if present
4. Key risks: stop level, time decay, anything in the warnings
5. A one-line reminder that this is rule-based decision support, not advice

Calculated analysis:
{payload}
"""

    try:
        client = OpenAI(api_key=api_key)
        response = client.responses.create(model=config.LLM_MODEL, input=prompt)
        return response.output_text
    except Exception as exc:
        return f"AI explanation could not be generated.\n\nReason: {exc}"


st.divider()
st.header("🤖 AI Market Interpretation")
st.caption("The AI explains the deterministic analysis; it does not generate the signal.")

ai_key = f"ai_{symbol}"

if st.button("✨ Generate AI Explanation", width="stretch"):
    with st.spinner("Generating market interpretation..."):
        st.session_state[ai_key] = generate_ai_explanation(symbol, overall, timeframe_analysis, rec)

if ai_key in st.session_state:
    st.markdown(st.session_state[ai_key])
else:
    st.info("Click 'Generate AI Explanation' to have the AI summarise the current analysis.")


# ============================================================
# BACKTEST RESULTS
# ============================================================

st.divider()
st.header("📊 Backtest Results")
st.caption(
    "Directional backtest on the index itself (CALL = long, PUT = short). "
    "Option premium effects (theta, IV) are not simulated."
)

try:
    trades = pd.read_csv(f"{symbol}_backtest_trades.csv")
    equity = pd.read_csv(f"{symbol}_equity_curve.csv")

    total_trades = len(trades)
    winning_trades = int((trades["pnl"] > 0).sum()) if total_trades else 0
    win_rate = winning_trades / total_trades * 100 if total_trades else 0

    b1, b2, b3, b4 = st.columns(4)
    b1.metric("Total Trades", total_trades)
    b2.metric("Win Rate", f"{win_rate:.1f}%")
    b3.metric("Winning Trades", winning_trades)
    b4.metric("Net P&L (points)", f"{trades['pnl'].sum():,.2f}" if total_trades else "0.00")

    if not equity.empty:
        st.subheader("Equity Curve")
        equity["timestamp"] = pd.to_datetime(equity["timestamp"])
        st.line_chart(equity.set_index("timestamp")["equity"], width="stretch")

    st.subheader("Trade Log")
    st.dataframe(trades, width="stretch", hide_index=True)

except FileNotFoundError:
    st.warning("Backtest CSV files were not found. Run `python backtester.py` first.")


# ============================================================
# ARCHITECTURE
# ============================================================

st.divider()

with st.expander("🏗️ System Architecture"):
    st.code(
        """
Market data (Groww API or synthetic)
    │
    ▼
Data provider ── completed candles only (no look-ahead)
    │
    ▼
Indicators: EMA, RSI, MACD, ATR, ADX, Bollinger, session VWAP/TWAP
    │
    ▼
Trend analyzer (per timeframe) ──► Multi-timeframe analyzer
                                      1h macro · 15m confirm · 5m timing
    │
    ▼
Options advisor ◄── option chain (PCR, OI walls, delta)
    │   BUY CALL / BUY PUT / NO TRADE + strike + levels
    ├──────────────► Dashboard
    └──────────────► AI explanation (explains, never decides)
""",
        language="text",
    )


st.divider()

st.caption(
    "⚠️ Decision support and research only, not financial advice. Option buyers can "
    "lose the entire premium. Backtest on real data, paper-trade, and size positions "
    "you can afford to lose before acting on any suggestion."
)
