"""
Single-timeframe multi-factor analysis.

Confidence here means agreement between technical evidence.
It is NOT the probability of a price move.
"""

import math

import pandas as pd


def _num(value, digits=2):
    """Plain Python float (or None) so results serialise cleanly."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(value) or math.isinf(value):
        return None
    return round(value, digits)


# ============================================================
# MARKET STRUCTURE
# ============================================================

def detect_market_structure(df: pd.DataFrame) -> dict:
    """
    Detect recent swing highs/lows (3-bar pivots) over the last 30 candles.
    The newest candle can never be a pivot, so there is no look-ahead.
    """

    if len(df) < 10:
        return {
            "structure": "INSUFFICIENT_DATA",
            "support": None,
            "resistance": None,
            "swing_high": None,
            "swing_low": None,
        }

    recent = df.tail(30).copy()

    recent["swing_high"] = (
        (recent["high"] > recent["high"].shift(1))
        & (recent["high"] > recent["high"].shift(-1))
    )
    recent["swing_low"] = (
        (recent["low"] < recent["low"].shift(1))
        & (recent["low"] < recent["low"].shift(-1))
    )

    swing_highs = recent.loc[recent["swing_high"], "high"].tolist()
    swing_lows = recent.loc[recent["swing_low"], "low"].tolist()

    support = min(swing_lows[-3:]) if swing_lows else recent["low"].min()
    resistance = max(swing_highs[-3:]) if swing_highs else recent["high"].max()

    if len(swing_highs) >= 2 and len(swing_lows) >= 2:
        higher_high = swing_highs[-1] > swing_highs[-2]
        higher_low = swing_lows[-1] > swing_lows[-2]
        lower_high = swing_highs[-1] < swing_highs[-2]
        lower_low = swing_lows[-1] < swing_lows[-2]

        if higher_high and higher_low:
            structure = "BULLISH_STRUCTURE"
        elif lower_high and lower_low:
            structure = "BEARISH_STRUCTURE"
        else:
            structure = "MIXED_STRUCTURE"
    else:
        structure = "INSUFFICIENT_SWINGS"

    return {
        "structure": structure,
        "support": _num(support),
        "resistance": _num(resistance),
        "swing_high": _num(swing_highs[-1]) if swing_highs else None,
        "swing_low": _num(swing_lows[-1]) if swing_lows else None,
    }


# ============================================================
# COMPONENTS
# ============================================================

def analyze_trend_component(latest, structure_data):
    score = 0
    evidence = []

    if latest["ema_fast"] > latest["ema_slow"] > latest["ema_50"]:
        score += 2
        evidence.append("EMA alignment is bullish (9 > 21 > 50)")
    elif latest["ema_fast"] < latest["ema_slow"] < latest["ema_50"]:
        score -= 2
        evidence.append("EMA alignment is bearish (9 < 21 < 50)")
    else:
        evidence.append("EMA alignment is mixed")

    structure = structure_data["structure"]

    if structure == "BULLISH_STRUCTURE":
        score += 2
        evidence.append("Market structure shows higher highs and higher lows")
    elif structure == "BEARISH_STRUCTURE":
        score -= 2
        evidence.append("Market structure shows lower highs and lower lows")
    elif structure == "MIXED_STRUCTURE":
        evidence.append("Market structure is mixed")
    else:
        evidence.append("Not enough swings to read market structure")

    return score, evidence


def analyze_momentum_component(latest):
    score = 0
    evidence = []
    warnings = []

    if latest["macd"] > latest["macd_signal"]:
        score += 1
        evidence.append("MACD momentum is bullish")
    else:
        score -= 1
        evidence.append("MACD momentum is bearish")

    rsi = latest["rsi"]

    if 55 <= rsi < 70:
        score += 1
        evidence.append("RSI supports bullish momentum")
    elif 30 < rsi <= 45:
        score -= 1
        evidence.append("RSI supports bearish momentum")
    elif rsi >= 70:
        warnings.append("RSI is overbought")
        evidence.append("RSI is overbought; bullish momentum may be extended")
    elif rsi <= 30:
        warnings.append("RSI is oversold")
        evidence.append("RSI is oversold; bearish momentum may be extended")
    else:
        evidence.append("RSI is neutral")

    return score, evidence, warnings


def analyze_position_component(latest):
    label = "VWAP" if bool(latest.get("vwap_volume_weighted", True)) else "session average (TWAP)"

    if latest["close"] > latest["vwap"]:
        return 1, [f"Price is above {label}"]
    return -1, [f"Price is below {label}"]


def analyze_strength_component(latest):
    score = 0
    evidence = []
    adx = latest["adx"]

    # ADX measures strength, not direction
    if adx >= 25:
        trend_strength = "STRONG"
        evidence.append("ADX indicates a strong trend")
    elif adx >= 18:
        trend_strength = "MODERATE"
        evidence.append("ADX indicates a developing trend")
    else:
        trend_strength = "WEAK"
        evidence.append("ADX indicates weak trend strength")

    # DI gives direction
    if latest["plus_di"] > latest["minus_di"]:
        score += 1
        evidence.append("+DI is above -DI")
    else:
        score -= 1
        evidence.append("-DI is above +DI")

    return score, trend_strength, evidence


def analyze_volatility(latest):
    warnings = []
    evidence = []
    bb_position = latest["bb_position"]

    if pd.isna(bb_position):
        evidence.append("Bollinger position unavailable")
    elif bb_position >= 0.85:
        warnings.append("Price is near the upper Bollinger Band")
        evidence.append("Price is near the upper Bollinger Band")
    elif bb_position <= 0.15:
        warnings.append("Price is near the lower Bollinger Band")
        evidence.append("Price is near the lower Bollinger Band")
    else:
        evidence.append("Price is inside the Bollinger Band range")

    return evidence, warnings


# ============================================================
# FINAL ANALYSIS
# ============================================================

def analyze_trend(df: pd.DataFrame) -> dict:
    latest = df.iloc[-1]

    structure_data = detect_market_structure(df)

    trend_score, trend_evidence = analyze_trend_component(latest, structure_data)
    momentum_score, momentum_evidence, momentum_warnings = analyze_momentum_component(latest)
    position_score, position_evidence = analyze_position_component(latest)
    strength_score, trend_strength, strength_evidence = analyze_strength_component(latest)
    volatility_evidence, volatility_warnings = analyze_volatility(latest)

    component_scores = {
        "trend": trend_score,
        "momentum": momentum_score,
        "position": position_score,
        "strength": strength_score,
    }

    # Trend 40%, Momentum 25%, Position 15%, Strength 20%
    weighted_score = (
        trend_score * 0.40
        + momentum_score * 0.25
        + position_score * 0.15
        + strength_score * 0.20
    )

    if weighted_score >= 1.20:
        bias = "STRONGLY_BULLISH"
    elif weighted_score >= 0.35:
        bias = "BULLISH"
    elif weighted_score <= -1.20:
        bias = "STRONGLY_BEARISH"
    elif weighted_score <= -0.35:
        bias = "BEARISH"
    else:
        bias = "NEUTRAL"

    positive = sum(score > 0 for score in component_scores.values())
    negative = sum(score < 0 for score in component_scores.values())
    active = positive + negative

    if active == 0:
        agreement = "LOW"
    else:
        ratio = max(positive, negative) / active
        agreement = "HIGH" if ratio >= 0.75 else "MODERATE" if ratio >= 0.50 else "LOW"

    if agreement == "HIGH" and trend_strength == "STRONG":
        confidence = "HIGH"
    elif agreement in ["HIGH", "MODERATE"] and trend_strength in ["STRONG", "MODERATE"]:
        confidence = "MODERATE-HIGH"
    elif agreement == "MODERATE":
        confidence = "MODERATE"
    else:
        confidence = "LOW"

    warnings = list(dict.fromkeys(momentum_warnings + volatility_warnings))

    return {
        "bias": bias,
        "confidence": confidence,
        "trend_strength": trend_strength,
        "weighted_score": round(float(weighted_score), 3),
        "trend_score": trend_score,
        "momentum_score": momentum_score,
        "position_score": position_score,
        "strength_score": strength_score,
        "timestamp": str(latest["timestamp"]) if "timestamp" in latest else None,
        "close": _num(latest["close"]),
        "rsi": _num(latest["rsi"]),
        "adx": _num(latest["adx"]),
        "atr": _num(latest["atr"]),
        "vwap": _num(latest["vwap"]),
        "macd": _num(latest["macd"]),
        "macd_signal": _num(latest["macd_signal"]),
        "bb_position": _num(latest["bb_position"], 3),
        "support": structure_data["support"],
        "resistance": structure_data["resistance"],
        "swing_high": structure_data["swing_high"],
        "swing_low": structure_data["swing_low"],
        "structure": structure_data["structure"],
        "evidence": trend_evidence + momentum_evidence + position_evidence
        + strength_evidence + volatility_evidence,
        "warnings": warnings,
    }
