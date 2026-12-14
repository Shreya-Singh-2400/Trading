"""
Shared analysis pipeline used by the dashboard, the CLI and the backtester.

    provider history -> indicators (computed once on full history)
                     -> slice completed candles as of a time
                     -> per-timeframe trend analysis
                     -> multi-timeframe view

Indicators are computed on the whole fetched history and then sliced, so
live analysis and backtests see identical indicator values for the same
candle, and nothing after the "as of" time is ever used.
"""

import pandas as pd

import config
from indicators import compute_all
from multi_timeframe_analyzer import analyze_multi_timeframe
from trend_analyzer import analyze_trend


def prepare_frames(provider, symbol_key, refresh=False) -> dict:
    """Fetch history for every timeframe and compute indicators once."""

    frames = {}

    for label, minutes in config.TIMEFRAMES.items():
        history = provider.get_history(symbol_key, minutes, refresh=refresh)

        if history.empty:
            frames[label] = history
            continue

        enriched = compute_all(history)
        enriched["close_time"] = provider.close_times(enriched, minutes).values
        frames[label] = enriched

    return frames


def analysis_asof(symbol_key, frames, asof):
    """
    Multi-timeframe analysis using only candles that had closed by `asof`.

    Returns (overall, timeframe_analysis), or (None, reason) when any
    timeframe does not yet have enough completed candles.
    """

    asof = pd.Timestamp(asof)
    timeframe_analysis = {}

    for label, minutes in config.TIMEFRAMES.items():
        df = frames.get(label)

        if df is None or df.empty:
            return None, f"No {label} data available."

        visible = df[df["close_time"] <= asof]
        visible = visible.tail(config.CANDLE_LIMITS.get(minutes, 300))

        if len(visible) < config.MIN_CANDLES_FOR_ANALYSIS:
            return None, (
                f"Only {len(visible)} completed {label} candles; "
                f"need {config.MIN_CANDLES_FOR_ANALYSIS}."
            )

        timeframe_analysis[label] = analyze_trend(visible.reset_index(drop=True))

    overall = analyze_multi_timeframe(symbol_key, timeframe_analysis)
    return overall, timeframe_analysis


def run_live_analysis(provider, symbol_key, include_chain=True):
    """
    Everything the dashboard / CLI needs for one symbol right now.

    Returns a dict with overall, timeframes, chain, chain_error,
    recommendation, asof, data_mode.
    """

    from options_advisor import recommend

    frames = prepare_frames(provider, symbol_key, refresh=True)
    asof = provider.now()

    overall, timeframes = analysis_asof(symbol_key, frames, asof)

    if overall is None:
        raise RuntimeError(f"{symbol_key}: {timeframes}")

    chain, next_chain, chain_error = None, None, None

    if include_chain:
        try:
            expiries = provider.get_upcoming_expiries(symbol_key, need=2)
            chain = provider.get_option_chain(symbol_key, expiries[0] if expiries else None)

            # Nearest expiry is (almost) today: also load the next one so the
            # advisor can offer a contract with more time left.
            if len(expiries) > 1 and (expiries[0] - pd.Timestamp(asof).date()).days <= config.NEAR_EXPIRY_DAYS:
                try:
                    next_chain = provider.get_option_chain(symbol_key, expiries[1])
                except Exception:
                    next_chain = None
        except Exception as exc:  # chain is optional confirmation only
            chain_error = str(exc)

    recommendation = recommend(
        symbol_key,
        overall,
        chain=chain,
        now=asof,
        apply_time_filters=provider.uses_real_clock,
        next_chain=next_chain,
    )

    if chain_error:
        recommendation["warnings"].append(
            f"Option chain unavailable ({chain_error}); strike suggestion and OI checks skipped."
        )

    last_5m = frames["5m"]
    last_5m = last_5m[last_5m["close_time"] <= pd.Timestamp(asof)]

    # Closes of the latest session (for the price line on the dashboard)
    session_closes = []
    if not last_5m.empty:
        last_day = pd.Timestamp(last_5m["timestamp"].iloc[-1]).date()
        today = last_5m[pd.to_datetime(last_5m["timestamp"]).dt.date == last_day]
        if len(today) < 12:  # very early in a session: include the previous one too
            today = last_5m.tail(len(today) + 75)
        session_closes = [
            (pd.Timestamp(t).strftime("%H:%M"), float(c))
            for t, c in zip(today["timestamp"], today["close"])
        ]

    return {
        "symbol": symbol_key,
        "data_mode": provider.name,
        "asof": asof,
        "last_candle": str(last_5m["timestamp"].iloc[-1]) if not last_5m.empty else None,
        "session_closes": session_closes,
        "overall": overall,
        "timeframes": timeframes,
        "chain": chain,
        "chain_error": chain_error,
        "recommendation": recommendation,
    }
