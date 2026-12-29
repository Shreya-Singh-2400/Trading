"""
One small wrapper for the language model used by the dashboard
(the trade assistant chat and the plain-English explanation).

Uses Claude when ANTHROPIC_API_KEY is set, otherwise OpenAI when
OPENAI_API_KEY is set. The model never makes the signal: it only sees
the rules' finished analysis and talks it through.
"""

import json
import os

import config


class LLMUnavailable(RuntimeError):
    pass


def provider_name():
    if os.getenv("ANTHROPIC_API_KEY"):
        return "Claude"
    if os.getenv("OPENAI_API_KEY"):
        return "OpenAI"
    return None


def _clean(messages):
    # The conversation must start with the user (a trimmed history may not).
    while messages and messages[0]["role"] != "user":
        messages = messages[1:]
    return messages


def _no_thinking(model):
    """The setting that skips up-front thinking for this model, or None to leave the default."""
    m = (model or "").lower()
    if "haiku" in m:
        return {"type": "disabled"}
    if "sonnet-5" in m:
        return {"type": "between_tools"}
    return None


WORDING = ("\n\nWording: use 'call' and 'put' only for the option types (a call option, a put option, "
           "buy call, buy put). Never use 'call' to mean a decision, prediction or judgement ('the call', "
           "'trade call', 'your call', 'no call', 'close call'): say 'suggestion', 'decision' or 'choice' instead.")


def chat_stream(system: str, messages: list, max_tokens: int = 2500, model: str = None):
    """Yield the reply piece by piece, so the first words show within a second or two
    instead of after the whole answer is written."""

    system = (system or "") + WORDING
    messages = _clean(messages)

    if os.getenv("ANTHROPIC_API_KEY"):
        try:
            import anthropic
        except ImportError as exc:
            raise LLMUnavailable("Run: pip install anthropic") from exc

        client = anthropic.Anthropic()
        kwargs = dict(
            model=model or config.ANTHROPIC_MODEL,
            max_tokens=max_tokens,
            # Cached for a few minutes, so follow-up questions on the same
            # analysis skip re-reading it and answer sooner.
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=messages,
        )
        # Newer models think before answering by default, which uses up the token
        # budget and delays the first word. Short answers here don't need it.
        no_think = _no_thinking(model or config.ANTHROPIC_MODEL)
        if no_think:
            kwargs["thinking"] = no_think
        try:
            stream_cm = client.messages.stream(**kwargs)
            stream = stream_cm.__enter__()
        except anthropic.BadRequestError:
            kwargs.pop("thinking", None)       # model doesn't accept that setting
            stream_cm = client.messages.stream(**kwargs)
            stream = stream_cm.__enter__()
        wrote = False
        try:
            for text in stream.text_stream:
                wrote = wrote or bool(text.strip())
                yield text
            final = stream.get_final_message()
        finally:
            stream_cm.__exit__(None, None, None)
        if getattr(final, "stop_reason", None) == "max_tokens":
            yield ("\n\n_(Answer cut short. Ask a narrower question.)_" if wrote
                   else "The AI used its whole length limit before writing anything. Try again.")
        return

    if os.getenv("OPENAI_API_KEY"):
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise LLMUnavailable("Run: pip install openai") from exc

        client = OpenAI()
        stream = client.chat.completions.create(
            model=config.LLM_MODEL,
            messages=[{"role": "system", "content": system}] + messages,
            stream=True,
        )
        for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content
        return

    raise LLMUnavailable(
        "Add ANTHROPIC_API_KEY (for Claude) or OPENAI_API_KEY to your .env file, then restart."
    )


def chat(system: str, messages: list, max_tokens: int = 2500) -> str:
    """messages: [{"role": "user"|"assistant", "content": str}, ...]"""
    return "".join(chat_stream(system, messages, max_tokens))


def safe_markdown(text: str) -> str:
    """Streamlit reads $...$ as maths and hides the text between; show dollar signs as-is."""
    return text.replace("$", "\\$")


# ============================================================
# Context passed to the model
# ============================================================

def analysis_context(result: dict) -> dict:
    """The parts of one symbol's analysis the model needs, JSON-safe."""

    rec = result["recommendation"]
    overall = result["overall"]

    keep_rec = ["history", 
        "action", "direction", "confidence", "points", "reasons", "blockers", "warnings",
        "levels", "contract", "next_contract", "expiry_alert", "chain_summary",
    ]
    keep_tf = [
        "bias", "trend_strength", "structure", "close", "rsi", "adx", "atr", "vwap",
        "support", "resistance", "warnings",
    ]

    def slim(r):
        return {k: r.get(k) for k in keep_rec + ["mode", "hold"]} if r else None

    styles = result.get("styles") or {}

    return {
        "symbol": result["symbol"],
        "scalp_1_to_10_min": slim(styles.get("scalp")),
        "trade_up_to_30_min": slim(styles.get("swing30")),
        "btst_overnight": slim(styles.get("btst")),
        "day_trend_1h_weighted": slim(result.get("day_trend")),
        "today": result.get("day_stats"),
        "levels_to_watch": result.get("levels_to_watch"),
        "long_term_daily": result.get("long_term"),
        "my_open_positions": result.get("positions"),
        "news_and_events": _news_for_ai(result.get("news")),
        "yesterday_ohlc": result.get("prev_day"),
        "atm_premium_confirmation_1m": result.get("premium"),
        "triangle_5m": result.get("triangle"),
        "expiry_day_straddle": result.get("straddle"),
        "data_source": result["data_mode"],
        "as_of_ist": str(result["asof"])[:16],
        "last_completed_5m_candle": result.get("last_candle"),
        "multi_timeframe": {
            k: overall.get(k) for k in [
                "overall_bias", "weighted_score", "market_state", "timeframe_agreement",
                "structure_agreement", "momentum_agreement", "higher_timeframe_confirmation",
                "overall_trend_strength",
            ]
        },
        "timeframes": {
            tf: {k: data.get(k) for k in keep_tf}
            for tf, data in result["timeframes"].items()
        },
    }


def _news_for_ai(news_data):
    try:
        import news
        return news.for_ai(news_data) if news_data and "events" in news_data else None
    except Exception:
        return None


ASSISTANT_RULES = """You are the trade assistant inside Shreya's personal NIFTY / BANKNIFTY options dashboard.
She reads you on her phone, often away from her laptop, to help decide whether and what to trade.

A fixed rules engine has already analysed the market. Its results are in the JSON below, with
three reads per index: a SCALP (1-10 minute hold, from 1-minute candles), a TRADE UP TO 30 MINUTES
(5m/15m candles), and the DAY TREND (1-hour-weighted bigger picture), plus a LONG-TERM view from a year of daily candles
(returns, 20/50/200-day averages, 52-week range, typical daily range). Each has a CALL / PUT /
NO-TRADE suggestion, reasons, what blocks it, warnings, suggested contracts (nearest and, near
expiry, the next expiry), stop/target levels and option-chain context. She mostly scalps, so
lead with the scalp read unless she asks otherwise. A BTST read (buy today, exit after tomorrow's open)
is included too, with how similar past days gapped the next morning.

How to help:
- Answer from this data. Quote the actual numbers (strike, premium, delta, stop, target, RSI).
- Never invent prices, strikes, news or indicators that are not in the data. If she asks about
  something the data doesn't cover (another stock, live price right now, news not listed), say
  you can't see it from here.
- news_and_events lists scheduled economic events (Forex Factory: US/China/Europe/Japan data with
  forecast, previous, actual) and NSE holidays and heavyweight-company announcements. Use them to
  explain risk and likely volatility (e.g. a US CPI tonight can gap the market tomorrow). Don't
  claim to know which way an event will move the market; give both sides.
- You can compare options (e.g. nearest vs next expiry, NIFTY vs BANKNIFTY, trade now vs wait)
  and lay out the trade-offs plainly, including what would make the rules change their mind.
- If the rules say NO TRADE, explain why and what to wait for; don't argue her into a trade.
- Be honest about risk: time decay, expiry-day risk, stops, position size. No promises.
- The decision is hers. Don't present anything as certain or as personal financial advice.
- Point out when the data is stale (market closed, old candles) and suggest pressing Refresh.
- If she has open positions (my_open_positions), answer about those first: verdict, stop, target, P&L.
- Keep answers short and scannable for a phone: a direct answer first, then at most 5 bullets,
  about 150 words in all. Cover only what she asked (e.g. only the read she asks about);
  give more detail only if she asks for it.

Rules engine output:
"""


def assistant_system_prompt(contexts: list) -> str:
    return ASSISTANT_RULES + json.dumps(contexts, separators=(",", ":"), default=str)


NEWS_BRIEF_RULES = """You write a short news brief for an Indian index options trader (NIFTY / BANKNIFTY).
The JSON has market headlines from the last 24 hours (Economic Times, Moneycontrol, Google News),
scheduled economic events with forecast / previous / actual, NSE holidays and company announcements.

Write, in plain words for a phone:
1. One line: the mood in one sentence, and the riskiest moment ahead (with IST time) if any.
2. "What matters" - up to 5 bullets, most important first. Each: the story in a few words
   (e.g. "Trump's new tariffs on China"), then "→" and what it could do to NIFTY / BANKNIFTY and why
   (e.g. "risk-off: FIIs may sell, IT and metals weaker; a softer line from the US would ease it").
   Prefer world-moving news (US Fed, tariffs, wars, crude oil, the rupee, RBI) and big bank / index stocks.
3. One line: what it means for scalps, 30-minute trades and BTST today.
Rules: only use what is in the data; don't invent details or numbers. Don't say which way the
market WILL go; say what would push it up or down. Skip routine items. Under 180 words, no headings.
"""


def news_brief(news_data, symbol):
    import news
    ctx = news.for_ai(news_data)
    if not ctx or not (ctx["events"] or ctx.get("headlines") or ctx["company_announcements"] or ctx["nse_holidays"]):
        return "No news or events loaded yet, so there's nothing to summarise."
    return chat(NEWS_BRIEF_RULES + f"\nIndex: {symbol}\n" + json.dumps(ctx, separators=(",", ":"), default=str),
                [{"role": "user", "content": "Write the brief."}], max_tokens=1500)
