"""
Long-term context from daily candles (about a year).

Gives the bigger picture behind the intraday signals:
  - returns over 1 / 3 / 6 months and 1 year
  - position against the 20 / 50 / 200-day averages and a trend label
  - 52-week high / low and the distance to them
  - typical daily range (14-day average true range) and how much of it
    today has already used
  - daily levels for "Levels to watch"

Uses completed daily candles only (today's forming candle is excluded).
"""

import pandas as pd


TRADING_DAYS = {"1M": 21, "3M": 63, "6M": 126, "1Y": 252}


def _r(v, d=2):
    return None if v is None or pd.isna(v) else round(float(v), d)


def long_term_view(daily: pd.DataFrame, price=None, today_range=None):
    if daily is None or len(daily) < 25:
        return None

    df = daily.sort_values("timestamp").reset_index(drop=True)
    close = df["close"].astype(float)
    price = float(price) if price else float(close.iloc[-1])

    returns = {}
    for label, n in TRADING_DAYS.items():
        if len(close) > n:
            returns[label] = _r((price / close.iloc[-1 - n] - 1) * 100)

    mas = {}
    for n in (20, 50, 200):
        if len(close) >= n:
            mas[n] = _r(close.tail(n).mean())

    # Trend label from price vs the 50- and 200-day averages and the 50-day slope
    trend, detail = "Sideways / mixed", []
    ma50, ma200 = mas.get(50), mas.get(200)
    slope50 = None
    if len(close) >= 60:
        slope50 = close.tail(50).mean() - close.iloc[-60:-10].mean()

    if ma50 and ma200:
        if price > ma50 > ma200 and (slope50 or 0) > 0:
            trend = "Uptrend"
        elif price < ma50 < ma200 and (slope50 or 0) < 0:
            trend = "Downtrend"
        detail.append(f"price {'above' if price > ma50 else 'below'} the 50-day average")
        detail.append(f"{'above' if price > ma200 else 'below'} the 200-day")
    elif ma50:
        trend = "Uptrend" if price > ma50 and (slope50 or 0) > 0 else "Downtrend" if price < ma50 and (slope50 or 0) < 0 else trend
        detail.append(f"price {'above' if price > ma50 else 'below'} the 50-day average")

    year = df.tail(TRADING_DAYS["1Y"])
    hi52, lo52 = float(year["high"].max()), float(year["low"].min())

    prev = df.iloc[-1]
    last20 = df.tail(20)

    tr = pd.concat([
        df["high"] - df["low"],
        (df["high"] - df["close"].shift()).abs(),
        (df["low"] - df["close"].shift()).abs(),
    ], axis=1).max(axis=1)
    atr_daily = float(tr.tail(14).mean())

    used = None
    if today_range and atr_daily:
        used = round(today_range / atr_daily * 100)

    return {
        "trend": trend,
        "trend_detail": ", ".join(detail),
        "returns_pct": returns,
        "moving_averages": mas,
        "high_52w": _r(hi52),
        "low_52w": _r(lo52),
        "from_high_52w_pct": _r((price / hi52 - 1) * 100),
        "from_low_52w_pct": _r((price / lo52 - 1) * 100),
        "avg_daily_range": _r(atr_daily, 0),
        "today_range": _r(today_range, 0) if today_range else None,
        "range_used_pct": used,
        "days_of_history": len(df),
        "levels": {
            "yesterday's high": _r(prev["high"]),
            "yesterday's low": _r(prev["low"]),
            "20-day high": _r(last20["high"].max()),
            "20-day low": _r(last20["low"].min()),
            "52-week high": _r(hi52),
            "52-week low": _r(lo52),
            "50-day average": mas.get(50),
            "200-day average": mas.get(200),
        },
    }
