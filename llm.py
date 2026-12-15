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


def chat(system: str, messages: list, max_tokens: int = 900) -> str:
    """messages: [{"role": "user"|"assistant", "content": str}, ...]"""

    # The conversation must start with the user (a trimmed history may not).
    while messages and messages[0]["role"] != "user":
        messages = messages[1:]

    if os.getenv("ANTHROPIC_API_KEY"):
        try:
            import anthropic
        except ImportError as exc:
            raise LLMUnavailable("Run: pip install anthropic") from exc

        client = anthropic.Anthropic()
        response = client.messages.create(
            model=config.ANTHROPIC_MODEL,
            max_tokens=max_tokens,
            system=system,
            messages=messages,
        )
        return "".join(block.text for block in response.content if getattr(block, "type", "") == "text")

    if os.getenv("OPENAI_API_KEY"):
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise LLMUnavailable("Run: pip install openai") from exc

        client = OpenAI()
        response = client.chat.completions.create(
            model=config.LLM_MODEL,
            messages=[{"role": "system", "content": system}] + messages,
        )
        return response.choices[0].message.content or ""

    raise LLMUnavailable(
        "Add ANTHROPIC_API_KEY (for Claude) or OPENAI_API_KEY to your .env file, then restart."
    )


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
  something the data doesn't cover (news, another stock, live price right now), say you can't
  see it from here.
- You can compare options (e.g. nearest vs next expiry, NIFTY vs BANKNIFTY, trade now vs wait)
  and lay out the trade-offs plainly, including what would make the rules change their mind.
- If the rules say NO TRADE, explain why and what to wait for; don't argue her into a trade.
- Be honest about risk: time decay, expiry-day risk, stops, position size. No promises.
- The decision is hers. Don't present anything as certain or as personal financial advice.
- Point out when the data is stale (market closed, old candles) and suggest pressing Refresh.
- If she has open positions (my_open_positions), answer about those first: verdict, stop, target, P&L.
- Keep answers short and scannable for a phone: a direct answer first, then a few bullets.

Rules engine output:
"""


def assistant_system_prompt(contexts: list) -> str:
    return ASSISTANT_RULES + json.dumps(contexts, indent=1, default=str)
