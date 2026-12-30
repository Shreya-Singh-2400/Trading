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

import time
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


def day_stats(candles, asof, official_prev_close=None):
    """Today's open / high / low / last and change vs the previous close."""
    if candles is None or len(candles) == 0:
        return None
    df = candles.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    asof = pd.Timestamp(asof)
    today = df[df["timestamp"].dt.date == asof.date()]
    before = df[df["timestamp"].dt.date < asof.date()]
    if today.empty:
        return None
    prev_close = official_prev_close or (float(before["close"].iloc[-1]) if not before.empty else None)
    last = float(today["close"].iloc[-1])
    return {
        "open": float(today["open"].iloc[0]),
        "high": float(today["high"].max()),
        "low": float(today["low"].min()),
        "last": last,
        "prev_close": prev_close,
        "change_pct": (last - prev_close) / prev_close * 100 if prev_close else None,
    }


def load_daily(provider, symbol_key, asof):
    """Completed daily candles, fetched at most once per day per symbol."""
    cache = provider.__dict__.setdefault("_daily_cache", {})
    key = (symbol_key, pd.Timestamp(asof).date())
    if key not in cache:
        try:
            cache[key] = provider.get_candles(symbol_key, 1440)
        except Exception:
            cache[key] = None
    return cache[key]


def load_one_min(provider, symbol_key):
    """1-minute candles (completed only), or None if unavailable."""
    try:
        df = provider.get_candles(symbol_key, 1)
        return df if df is not None and len(df) >= 2 else None
    except Exception:
        return None


def price_line(provider, symbol_key, last_5m, asof, one_min=None):
    """
    Points for the dashboard's price line: the latest session's 1-minute
    closes (so the open shows up within minutes), falling back to 5-minute
    candles if 1-minute data isn't available. Display only: the signal
    always comes from 5m / 15m / 1h candles.
    """

    asof = pd.Timestamp(asof)
    candles, interval = None, None

    if one_min is not None:
        candles, interval = one_min, "1 min"

    if candles is None:
        candles, interval = last_5m, "5 min"

    if candles is None or candles.empty:
        return {"points": [], "interval": interval, "last": None}

    stamps = pd.to_datetime(candles["timestamp"])
    last_day = stamps.iloc[-1].date()
    session = candles[stamps.dt.date == last_day]

    # Just after the open there are only a couple of points: show the
    # previous session too so the line has context.
    if len(session) < 3:
        session = candles.tail(len(session) + (375 if interval == "1 min" else 75))

    def label(ts):
        ts = pd.Timestamp(ts)
        return ts.strftime("%H:%M") if ts.date() == asof.date() else ts.strftime("%d %b %H:%M")

    # Trace each candle's path (open, then the high/low it reached first in
    # the usual order, then close) so the line shows the real moves within
    # each minute rather than a smooth close-to-close line.
    points = []
    for t, o, h, l, c in zip(session["timestamp"], session["open"], session["high"], session["low"], session["close"]):
        lab = label(t)
        o, h, l, c = float(o), float(h), float(l), float(c)
        path = (o, l, h, c) if c >= o else (o, h, l, c)
        points += [(lab, v) for v in path]
    return {"points": points, "interval": interval, "last": str(pd.Timestamp(session["timestamp"].iloc[-1]))}


def levels_to_watch(stats, timeframes, price=None, long_term=None, prev_day=None):
    """
    Nearest price levels above and below the current price, from today's
    high / low / average, yesterday's close and the 5m / 15m / 1h support and
    resistance. Each side lists up to three levels: the one to cross, then up
    to two targets the move could run to. Levels, not forecasts.
    """

    tf = {k: (timeframes or {}).get(k) or {} for k in ("5m", "15m", "1h")}
    stats = stats or {}
    price = price or stats.get("last") or tf["5m"].get("close")
    if not isinstance(price, (int, float)):
        return None

    candidates = [
        ("today's high", stats.get("high")),
        ("today's low", stats.get("low")),
        ("yesterday's close", stats.get("prev_close")),
        ("today's average", tf["5m"].get("vwap")),
        ("5-min resistance", tf["5m"].get("resistance")),
        ("5-min support", tf["5m"].get("support")),
        ("15-min resistance", tf["15m"].get("resistance")),
        ("15-min support", tf["15m"].get("support")),
        ("1-hour resistance", tf["1h"].get("resistance")),
        ("1-hour support", tf["1h"].get("support")),
    ]
    if long_term:
        candidates += list(long_term.get("levels", {}).items())
    if prev_day:
        candidates += [("yesterday's high", prev_day.get("high")), ("yesterday's low", prev_day.get("low")),
                       ("yesterday's open", prev_day.get("open"))]
    candidates = [(n, float(v)) for n, v in candidates if isinstance(v, (int, float))]

    gap = price * 0.0002          # ignore levels practically at the price
    merge = price * 0.0005        # treat levels this close as one

    def side(items, reverse):
        items = sorted(items, key=lambda x: x[1], reverse=reverse)
        kept = []
        for name, value in items:
            if kept and abs(value - kept[-1][1]) <= merge:
                continue
            kept.append((name, round(value, 2)))
        return kept[:3]

    def relabel(name, flip_from, flip_to):
        # a resistance below the price acts as support (and vice versa)
        return name.replace(flip_from, f"level, former {flip_from}") if flip_from in name else name

    above = side([(relabel(n, "support", "resistance"), v) for n, v in candidates if v > price + gap], reverse=False)
    below = side([(relabel(n, "resistance", "support"), v) for n, v in candidates if v < price - gap], reverse=True)
    return {"price": round(float(price), 2), "above": above, "below": below}


def run_live_analysis(provider, symbol_key, include_chain=True):
    """
    Everything the dashboard / CLI needs for one symbol right now.

    Returns a dict with overall, timeframes, chain, chain_error,
    recommendation, asof, data_mode.
    """

    from options_advisor import recommend
    from opening_advisor import in_opening_window, opening_recommend
    from short_term import scalp_recommend, swing_recommend
    from longterm import long_term_view
    from positions import analyse_positions
    from btst import btst_recommend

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

    one_min = load_one_min(provider, symbol_key)
    chart = price_line(provider, symbol_key, last_5m, asof, one_min)

    try:
        official_prev = provider.get_previous_close(symbol_key)
    except Exception:
        official_prev = None
    stats = day_stats(one_min if one_min is not None else last_5m, asof, official_prev)

    daily = load_daily(provider, symbol_key, asof)
    long_term = long_term_view(
        daily,
        price=(stats or {}).get("last"),
        today_range=((stats or {}).get("high") or 0) - ((stats or {}).get("low") or 0) if stats else None,
    )

    # Yesterday's levels, CALL/PUT premium charts, triangle, stop candidates
    ctx = lead_context(provider, symbol_key, chain, daily, last_5m, stats, timeframes, asof)
    # The regular 1h-weighted read is the bigger picture ("day trend").
    day_trend = recommendation
    real = provider.uses_real_clock

    scalp = scalp_recommend(
        symbol_key, one_min, frames, chain=chain, next_chain=next_chain, now=asof, real_clock=real, ctx=ctx,
    )

    # Up to 30 minutes. In the first minutes of the session the 5m/15m rules
    # have little from today, so use the opening-range breakout instead.
    if (real or config.OPENING_MODE_FORCE) and (config.OPENING_MODE_FORCE or in_opening_window(asof)):
        swing = opening_recommend(
            symbol_key, one_min, overall, chain=chain, next_chain=next_chain, now=asof,
            prev_close=(stats or {}).get("prev_close"),
        )
        swing["hold"] = f"up to {config.SWING_MAX_HOLD_MIN} minutes"
    else:
        swing = swing_recommend(
            symbol_key, timeframes, frames, chain=chain, next_chain=next_chain, now=asof, real_clock=real,
            day_stats=stats, long_term=long_term, ctx=ctx,
        )

    btst = btst_recommend(
        symbol_key, one_min, daily, stats, overall, long_term,
        chain=chain, next_chain=next_chain, now=asof, real_clock=real,
    )

    # Forecast model: what is likely next (trained on Groww history, tested on unseen days)
    fc, fc_status = None, None
    try:
        import forecast as fmod
        import forecast_signal
        fc_status = fmod.STATUS.get(symbol_key)
        if real and provider.name != "dummy":
            fc = fmod.apply_live_correction(
                symbol_key, fmod.predict(symbol_key, last_5m, daily, fmod.fetch_extra(provider, symbol_key)))
            if fc:
                fmod.log_forecast(symbol_key, fc)
                fmod.score_log(symbol_key, one_min)
        fcast = forecast_signal.recommend(symbol_key, fc, fc_status, chain, next_chain, asof, real, ctx=ctx,
                                          rule_styles={"scalp": scalp, "swing30": swing})
    except Exception as exc:
        fcast = {"symbol": symbol_key, "mode": "forecast", "action": "NO_TRADE", "direction": None,
                 "confidence": "NONE", "points": 0, "max_points": 5, "reasons": [], "warnings": [],
                 "blockers": [f"Forecast unavailable: {str(exc)[:200]}"], "levels": None, "contract": None,
                 "next_contract": None, "expiry_alert": None, "chain_summary": None, "hold": None}

    # When the model has a proven edge and disagrees with a rule-based read, say so on that read
    if fc and (fc.get("report") or {}).get("has_edge"):
        for rec in (scalp, swing):
            if rec.get("action") in ("BUY_CALL", "BUY_PUT"):
                p_up = fc["up_30"]
                against = (rec["action"] == "BUY_CALL" and p_up < 0.45) or (rec["action"] == "BUY_PUT" and p_up > 0.55)
                if against:
                    rec["warnings"].insert(0, f"The forecast model disagrees: {max(p_up, 1 - p_up) * 100:.0f}% chance of a "
                                              f"{'fall' if p_up < 0.5 else 'rise'} in 30 minutes. Consider sitting this one out.")

    # Scheduled events and news (cached; never breaks the analysis)
    try:
        import news as news_mod
        news_data = news_mod.load(symbol_key)
        news_mod.apply_to_signals({"scalp": scalp, "swing30": swing, "btst": btst, "forecast": fcast}, news_data,
                                  news_data["now"], real)
    except Exception as exc:
        news_data = {"error": str(exc)}
    # Signal log: record new BUY signals and score earlier ones (live data, market hours only)
    if real and provider.name != "dummy":
        try:
            import signal_log
            signal_log.evaluate(symbol_key, one_min)
            t = pd.Timestamp(asof)
            if t.weekday() < 5 and (9, 15) <= (t.hour, t.minute) < (15, 30):
                signal_log.record(symbol_key, {"forecast": fcast, "scalp": scalp, "swing30": swing, "btst": btst}, asof)
        except Exception:
            pass

    recommendation = swing
    regular_recommendation = day_trend

    result = {
        "symbol": symbol_key,
        "data_mode": provider.name,
        "asof": asof,
        "last_candle": str(last_5m["timestamp"].iloc[-1]) if not last_5m.empty else None,
        "session_closes": chart["points"],
        "chart_interval": chart["interval"],
        "chart_last": chart["last"],
        "overall": overall,
        "timeframes": timeframes,
        "chain": chain,
        "next_chain": next_chain,
        "chain_error": chain_error,
        "recommendation": recommendation,
        "regular_recommendation": regular_recommendation,
        "day_trend": day_trend,
        "styles": {"forecast": fcast, "scalp": scalp, "swing30": swing, "btst": btst},
        "forecast": fc,
        "forecast_status": fc_status,
        "opening_range": opening_range(last_5m, asof),
        "news": news_data,
        "prev_day": ctx.get("prev_day"),
        "premium": ctx.get("premium"),
        "premium_charts": ctx.get("premium_charts"),
        "premium_error": ctx.get("premium_error"),
        "spot_1m": one_min.tail(120).reset_index(drop=True) if one_min is not None and len(one_min) else None,
        "triangle": ctx.get("triangle"),
        "straddle": expiry_straddle(chain, stats, long_term, symbol_key, asof),
        "day_stats": stats,
        "levels_to_watch": levels_to_watch(stats, timeframes, long_term=long_term, prev_day=ctx.get("prev_day")),
        "long_term": long_term,
    }

    # Last few completed 5-min candles (for pullback checks on open positions)
    result["last_5m_candles"] = (
        last_5m[["open", "high", "low", "close"]].tail(12).astype(float).to_dict("records")
        if last_5m is not None and len(last_5m) else []
    )
    # Typical 5-min candle size (average true range of the last 14): sets how far a stop must be from the price
    result["atr5"] = None
    if last_5m is not None and len(last_5m) >= 15:
        h, l, c = (last_5m[k].astype(float) for k in ("high", "low", "close"))
        tr = pd.concat([h - l, (h - c.shift(1)).abs(), (l - c.shift(1)).abs()], axis=1).max(axis=1)
        result["atr5"] = round(float(tr.tail(14).mean()), 2)

    # Your open positions on this index (Groww only; skipped if unavailable)
    result["positions"] = []
    result["positions_error"] = None
    if config.SHOW_POSITIONS:
        try:
            raw = provider.get_positions(symbol_key)
            result["positions"] = analyse_positions(
                raw, symbol_key, result, [chain, next_chain], quote_fn=provider.get_option_ltp,
            )
        except Exception as exc:
            result["positions_error"] = str(exc)
    # Today's F&O P&L across all contracts (both indices, closed and open), like Groww's "Overall P&L"
    try:
        result["fno_pnl"] = provider.fno_pnl_today()
    except Exception:
        result["fno_pnl"] = None

    # F&O balance for the "what it costs / can I afford it" panel
    result["balance"], result["balance_error"] = None, None
    try:
        result["balance"] = provider.get_balance()
    except Exception as exc:
        result["balance_error"] = str(exc)

    # Market movers and breadth: the index's own stocks (one price call; yesterday's closes cached daily)
    result["movers"], result["breadth_all"] = None, None
    if getattr(provider, "uses_real_clock", False) or config.DATA_MODE == "groww":
        try:
            import movers
            result["movers"] = movers.read(provider, symbol_key, today=f"{asof:%Y-%m-%d}")
            # Whole market: NSE's own Market Statistics (all traded stocks) when NSE answers,
            # otherwise our count over the Nifty 500 from Groww prices
            try:
                import nse_stats
                result["breadth_all"] = nse_stats.read()
            except Exception:
                result["breadth_all"] = None
            if not result["breadth_all"]:
                try:
                    result["breadth_all"] = movers.broad(provider, today=f"{asof:%Y-%m-%d}")
                except Exception:
                    result["breadth_all"] = None
            chg = None
            if stats and stats.get("prev_close") and stats.get("last"):
                chg = (stats["last"] / stats["prev_close"] - 1) * 100
            seen = set()
            for rec in [recommendation] + list(result["styles"].values()):
                if rec and id(rec) not in seen:
                    seen.add(id(rec))
                    movers.check(rec, result["movers"], chg)
                    movers.check_broad(rec, result.get("breadth_all"))
        except Exception:
            result["movers"] = None

    # Lead's setups and pre-open read; breadth logged through the day
    hm = (pd.Timestamp(asof).hour, pd.Timestamp(asof).minute)
    day = f"{asof:%Y-%m-%d}"
    result["setups"], result["preopen"], result["breadth_trend"] = {}, None, None
    try:
        import patterns
        f15 = frames.get("15m")
        if f15 is not None and "close_time" in f15:
            f15 = f15[f15["close_time"] <= pd.Timestamp(asof)]
        trend_hint = {"BULLISH": 1, "BEARISH": -1}.get((overall or {}).get("overall_bias"), 0)
        result["setups"] = {
            "marubozu_5m": patterns.marubozu(last_5m, "5m"),
            "marubozu_15m": patterns.marubozu(f15, "15m"),
            "second_dip": patterns.second_dip(one_min, trend_hint),
        }
    except Exception:
        result["setups"] = {}
    try:   # a setup in your position's direction backs it (Hold, not Caution, while it's fresh)
        from positions import back_with_setups
        back_with_setups(result.get("positions"), result["setups"])
    except Exception:
        pass
    try:   # track record of each setup (live data, market hours only)
        import rules_log
        if provider.uses_real_clock and (9, 15) <= hm <= (15, 30):
            spot = float(one_min["close"].iloc[-1]) if one_min is not None and len(one_min) else None
            rules_log.record(symbol_key, result["setups"], spot, asof)
            rules_log.evaluate(symbol_key, one_min)
    except Exception:
        pass
    try:
        import preopen
        open_chg = None
        if one_min is not None and len(one_min) and stats and stats.get("prev_close"):
            today_1m = one_min[pd.to_datetime(one_min["timestamp"]).dt.date == pd.Timestamp(asof).date()]
            if len(today_1m):
                open_chg = (float(today_1m["open"].iloc[0]) / stats["prev_close"] - 1) * 100
        result["preopen"] = preopen.read(symbol_key, day, hm, open_chg, result.get("movers"),
                                         provider if provider.uses_real_clock else None)
        if provider.uses_real_clock and (9, 15) <= hm <= (15, 30):
            preopen.log_breadth(symbol_key, day, hm, result.get("movers"), result.get("breadth_all"),
                                (stats or {}).get("last"))
        result["breadth_trend"] = preopen.trend(symbol_key, day)
    except Exception:
        result["preopen"] = result.get("preopen")
    try:
        seen = set()
        for key, rec in [("swing30", recommendation)] + list(result["styles"].items()):
            if rec and id(rec) not in seen:
                seen.add(id(rec))
                patterns.apply(rec, result["setups"])
                if key in ("scalp", "swing30"):
                    _forecast_check(rec, result.get("forecast"), "15" if key == "scalp" else "30")
                preopen.apply(rec, result["preopen"], hm)
    except Exception:
        pass

    return result


def _forecast_check(rec, fc, horizon):
    """The forecast model as a second opinion on a rule-based buy: agrees -> reason, disagrees -> caution."""
    if not rec or not fc or rec.get("action") not in ("BUY_CALL", "BUY_PUT"):
        return
    p_up = fc.get(f"up_{horizon}")
    if not isinstance(p_up, (int, float)) or abs(p_up - 0.5) < 0.03:      # 47-53%: no opinion worth adding
        return
    want_up = rec["action"] == "BUY_CALL"
    agrees = (p_up > 0.5) == want_up
    pct = round((p_up if p_up > 0.5 else 1 - p_up) * 100)
    move = "up" if p_up > 0.5 else "down"
    if agrees:
        rec.setdefault("reasons", []).append(f"Forecast model agrees: {pct}% chance of {move} in {horizon} min.")
    else:
        rec.setdefault("warnings", []).append(f"Forecast model leans the other way: {pct}% chance of {move} in {horizon} min.")


# ============================================================
# Lead rules: context
# ============================================================

def lead_context(provider, symbol_key, chain, daily, last_5m, stats, timeframes, asof):
    import lead_rules

    ctx = {"prev_day": lead_rules.prev_day(daily, asof)}
    ctx["prev5"] = last_5m.iloc[-1] if last_5m is not None and len(last_5m) else None
    ctx["triangle"] = lead_rules.triangle(last_5m) if last_5m is not None else None

    tf = timeframes or {}
    pdl = ctx["prev_day"] or {}
    stats = stats or {}
    ctx["stop_levels"] = {
        "yesterday's high": pdl.get("high"), "yesterday's low": pdl.get("low"),
        "yesterday's open": pdl.get("open"), "yesterday's close": pdl.get("close") or stats.get("prev_close"),
        "today's high": stats.get("high"), "today's low": stats.get("low"),
        "today's average": (tf.get("5m") or {}).get("vwap"),
        "5-min support": (tf.get("5m") or {}).get("support"), "5-min resistance": (tf.get("5m") or {}).get("resistance"),
        "15-min support": (tf.get("15m") or {}).get("support"), "15-min resistance": (tf.get("15m") or {}).get("resistance"),
    }

    # At-the-money CALL and PUT, 1-minute premium candles (today)
    ctx["premium"], ctx["premium_charts"] = None, None
    rows = chain.get("rows") if chain else None
    if rows is not None and not rows.empty and chain.get("underlying_ltp"):
        spot = float(chain["underlying_ltp"])
        atm = rows.iloc[(rows["strike"] - spot).abs().argsort().iloc[0]]
        err = None
        try:
            ce = provider.get_option_candles(symbol_key, chain.get("expiry"), float(atm["strike"]), "CE")
            pe = provider.get_option_candles(symbol_key, chain.get("expiry"), float(atm["strike"]), "PE")
        except Exception as exc:
            ce = pe = None
            err = str(exc)
        if ce is not None and pe is not None and len(ce) and len(pe):
            ctx["premium"] = lead_rules.premium_read(ce, pe)
            ctx["premium_charts"] = {
                "strike": float(atm["strike"]), "expiry": chain.get("expiry"),
                "ce": ce.tail(400).reset_index(drop=True), "pe": pe.tail(400).reset_index(drop=True),
            }
            _LAST_PREM[symbol_key] = (time.time(), ctx["premium"], ctx["premium_charts"])
        else:
            # Groww didn't send the premium candles this time: keep the last ones (up to 15 min) with a note,
            # rather than the CALL and PUT charts vanishing
            last = _LAST_PREM.get(symbol_key)
            if last and time.time() - last[0] < 900:
                ctx["premium"] = last[1]
                ctx["premium_charts"] = dict(last[2], stale_at=time.strftime("%H:%M", time.localtime(last[0])))
            ctx["premium_error"] = ("Groww didn't send the CALL and PUT premium candles just now"
                                    + (" (connection)" if err and any(w in err.lower() for w in ("connection", "timed out", "retries")) else "")
                                    + ". Trying again at the next refresh.")
            if not _chain_hours():
                ctx.pop("premium_error", None)        # after the close a missing read is expected: no note
    elif _chain_hours():
        ctx["premium_error"] = "The option chain couldn't be read just now, so the CALL and PUT charts are missing. Trying again at the next refresh."
    return ctx


_LAST_PREM = {}


def _chain_hours():
    """Now (the real clock, not the last candle's time) is within F&O trading hours."""
    from data_provider import now_ist
    t = now_ist()
    close = tuple(int(x) for x in config.FNO_CLOSE.split(":"))
    return t.weekday() < 5 and (9, 15) <= (t.hour, t.minute) < close


def expiry_straddle(chain, stats, long_term, symbol_key, asof):
    """Straddle numbers, only on the nearest expiry's last day."""
    import lead_rules
    if not chain or str(chain.get("expiry"))[:10] != f"{pd.Timestamp(asof):%Y-%m-%d}":
        return None
    spot = float(chain.get("underlying_ltp") or 0) or (stats or {}).get("last")
    lot = config.SYMBOLS[symbol_key].get("lot_size", 1)
    return lead_rules.straddle(chain, spot, lot, long_term, stats)


def opening_range(last_5m, asof):
    """Today's first 5-minute candle: high, low and middle (None before 09:20)."""
    if last_5m is None or not len(last_5m):
        return None
    t = pd.to_datetime(last_5m["timestamp"])
    today = last_5m[t.dt.date == pd.Timestamp(asof).date()]
    if today.empty:
        return None
    first = today.iloc[0]
    hi, lo = float(first["high"]), float(first["low"])
    return {"high": hi, "low": lo, "mid": (hi + lo) / 2}
