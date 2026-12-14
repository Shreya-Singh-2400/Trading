"""
Walk-forward backtest of the CALL / PUT advisor.

What it measures
----------------
Whether the advisor's DIRECTION calls were right, by trading the
underlying index: BUY_CALL -> long the index, BUY_PUT -> short the index,
with ATR-based stop/target, signal exits and (on real data) an intraday
square-off. P&L is in index points x POSITION_SIZE.

What it does NOT measure
------------------------
Actual option P&L. Option premiums also move with theta, IV and gamma,
so a correct direction can still lose money on an option buy. Treat a
good result here as necessary, not sufficient.

Look-ahead protection
---------------------
At the close of each 5m candle the analysis only sees candles that had
closed by then; entries fill at the NEXT candle's open. If a candle
touches both stop and target, the stop is assumed to hit first.

Synthetic-data results say nothing about real-world profitability.

Run:  python backtester.py            (uses DATA_MODE from .env)
"""

import pandas as pd

import config
from data_provider import get_provider
from engine import analysis_asof, prepare_frames
from options_advisor import recommend


# ============================================================
# EXECUTION HELPERS
# ============================================================

def _hhmm(text):
    hours, minutes = text.split(":")
    return int(hours), int(minutes)


def apply_entry_cost(price, direction):
    """Adverse slippage + cost: longs pay more, shorts receive less."""
    friction = price * (config.SLIPPAGE_PCT + config.TRANSACTION_COST_PCT)
    return price + friction if direction == "LONG" else price - friction


def apply_exit_cost(price, direction):
    friction = price * (config.SLIPPAGE_PCT + config.TRANSACTION_COST_PCT)
    return price - friction if direction == "LONG" else price + friction


def check_stop_or_target(position, candle):
    """Conservative: if both levels are inside one candle, the stop wins."""

    if position["direction"] == "LONG":
        if candle["low"] <= position["stop"]:
            return "STOP", position["stop"]
        if candle["high"] >= position["target"]:
            return "TARGET", position["target"]
    else:
        if candle["high"] >= position["stop"]:
            return "STOP", position["stop"]
        if candle["low"] <= position["target"]:
            return "TARGET", position["target"]

    return None, None


def close_position(position, raw_exit_price, exit_time, reason):
    exit_price = apply_exit_cost(raw_exit_price, position["direction"])
    sign = 1 if position["direction"] == "LONG" else -1
    pnl = sign * (exit_price - position["entry_price"]) * config.POSITION_SIZE

    return {
        "signal": position["signal"],
        "direction": position["direction"],
        "confidence": position["confidence"],
        "entry_time": position["entry_time"],
        "entry_price": round(position["entry_price"], 2),
        "stop": round(position["stop"], 2),
        "target": round(position["target"], 2),
        "exit_time": exit_time,
        "exit_price": round(exit_price, 2),
        "reason": reason,
        "pnl": round(pnl, 2),
    }


def _should_exit_on_signal(position, rec, overall):
    bias = overall.get("overall_bias", "NEUTRAL")
    if position["direction"] == "LONG":
        return rec["action"] == "BUY_PUT" or bias in ("BEARISH", "STRONGLY_BEARISH")
    return rec["action"] == "BUY_CALL" or bias in ("BULLISH", "STRONGLY_BULLISH")


# ============================================================
# BACKTEST
# ============================================================

def run_backtest(symbol_key, provider=None, days=None):
    days = days or config.BACKTEST_DAYS

    if provider is None:
        # Fetch enough history for the walk window plus indicator warm-up.
        provider = get_provider(lookback_days={
            5: days + 3,
            15: days + 30,
            60: days + 90,
        })

    print()
    print("=" * 60)
    print(f"Running backtest: {symbol_key} ({provider.name} data, last {days} days)")
    print("=" * 60)

    frames = prepare_frames(provider, symbol_key)
    candles = frames["5m"]

    if candles.empty:
        raise ValueError(f"No 5m data available for {symbol_key}")

    start = candles["timestamp"].max() - pd.Timedelta(days=days)
    walk = candles[candles["timestamp"] >= start].reset_index(drop=True)

    squareoff = _hhmm(config.INTRADAY_SQUAREOFF) if provider.uses_real_clock else None

    capital = config.INITIAL_CAPITAL
    position = None
    trades = []
    equity_records = []
    skipped = 0

    for i in range(len(walk) - 1):
        candle = walk.iloc[i]
        next_candle = walk.iloc[i + 1]
        bar_close = candle["close_time"]

        # ---------- manage open position inside this candle ----------
        if position is not None and candle["timestamp"] >= position["entry_time"]:
            reason, price = check_stop_or_target(position, candle)

            if reason is None and squareoff:
                t = pd.Timestamp(candle["timestamp"])
                if (t.hour, t.minute) >= squareoff:
                    reason, price = "INTRADAY_SQUAREOFF", candle["close"]

            if reason is not None:
                trade = close_position(position, price, candle["timestamp"], reason)
                capital += trade["pnl"]
                trades.append(trade)
                position = None

        # ---------- decide at this candle's close ----------
        overall, _ = analysis_asof(symbol_key, frames, bar_close)

        if overall is None:
            skipped += 1
        else:
            rec = recommend(
                symbol_key,
                overall,
                chain=None,
                now=bar_close,
                apply_time_filters=provider.uses_real_clock,
            )

            if position is not None and _should_exit_on_signal(position, rec, overall):
                trade = close_position(position, candle["close"], bar_close, "SIGNAL_EXIT")
                capital += trade["pnl"]
                trades.append(trade)
                position = None

            same_session = (
                pd.Timestamp(next_candle["timestamp"]).date()
                == pd.Timestamp(candle["timestamp"]).date()
            )

            if (
                position is None
                and rec["action"] in ("BUY_CALL", "BUY_PUT")
                and rec["levels"]
                and (same_session or not provider.uses_real_clock)
            ):
                direction = "LONG" if rec["action"] == "BUY_CALL" else "SHORT"
                entry = apply_entry_cost(next_candle["open"], direction)
                atr = rec["levels"]["atr_15m"]
                sign = 1 if direction == "LONG" else -1

                position = {
                    "signal": rec["action"],
                    "direction": direction,
                    "confidence": rec["confidence"],
                    "entry_time": next_candle["timestamp"],
                    "entry_price": entry,
                    "stop": next_candle["open"] - sign * config.STOP_ATR_MULT * atr,
                    "target": next_candle["open"] + sign * config.TARGET_ATR_MULT * atr,
                }

        # ---------- mark to market ----------
        unrealized = 0.0
        if position is not None and candle["timestamp"] >= position["entry_time"]:
            sign = 1 if position["direction"] == "LONG" else -1
            unrealized = sign * (candle["close"] - position["entry_price"]) * config.POSITION_SIZE

        equity_records.append({"timestamp": bar_close, "equity": round(capital + unrealized, 2)})

    if position is not None:
        last = walk.iloc[-1]
        trade = close_position(position, last["close"], last["close_time"], "END_OF_DATA")
        capital += trade["pnl"]
        trades.append(trade)
        equity_records.append({"timestamp": last["close_time"], "equity": round(capital, 2)})

    if skipped:
        print(f"Skipped {skipped} candles without enough warm-up history.")

    return capital, trades, equity_records


# ============================================================
# METRICS
# ============================================================

def calculate_metrics(final_capital, trades, equity_records):
    net_pnl = final_capital - config.INITIAL_CAPITAL
    wins = [t for t in trades if t["pnl"] > 0]
    losses = [t for t in trades if t["pnl"] < 0]

    total_profit = sum(t["pnl"] for t in wins)
    total_loss = abs(sum(t["pnl"] for t in losses))

    if equity_records:
        equity = pd.DataFrame(equity_records)["equity"]
        max_drawdown = float((equity - equity.cummax()).min())
    else:
        max_drawdown = 0.0

    by_signal = {}
    for signal in ("BUY_CALL", "BUY_PUT"):
        subset = [t for t in trades if t["signal"] == signal]
        if subset:
            by_signal[signal] = {
                "trades": len(subset),
                "win_rate": sum(t["pnl"] > 0 for t in subset) / len(subset) * 100,
                "pnl": sum(t["pnl"] for t in subset),
            }

    return {
        "initial_capital": config.INITIAL_CAPITAL,
        "final_capital": final_capital,
        "net_pnl": net_pnl,
        "return_pct": net_pnl / config.INITIAL_CAPITAL * 100,
        "total_trades": len(trades),
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "win_rate": len(wins) / len(trades) * 100 if trades else 0.0,
        "average_win": total_profit / len(wins) if wins else 0.0,
        "average_loss": -total_loss / len(losses) if losses else 0.0,
        "profit_factor": total_profit / total_loss if total_loss > 0 else None,
        "max_drawdown": max_drawdown,
        "by_signal": by_signal,
    }


def save_results(symbol_key, trades, equity_records):
    pd.DataFrame(trades, columns=[
        "signal", "direction", "confidence", "entry_time", "entry_price", "stop",
        "target", "exit_time", "exit_price", "reason", "pnl",
    ]).to_csv(f"{symbol_key}_backtest_trades.csv", index=False)

    pd.DataFrame(equity_records, columns=["timestamp", "equity"]).to_csv(
        f"{symbol_key}_equity_curve.csv", index=False
    )


def print_results(symbol_key, metrics):
    print()
    print("=" * 60)
    print(f"BACKTEST RESULTS: {symbol_key}  (P&L in index points x {config.POSITION_SIZE})")
    print("=" * 60)
    print(f"Net P&L         : {metrics['net_pnl']:,.2f}")
    print(f"Total trades    : {metrics['total_trades']}")
    print(f"Win rate        : {metrics['win_rate']:.2f}%")
    print(f"Winning / losing: {metrics['winning_trades']} / {metrics['losing_trades']}")
    print(f"Average win     : {metrics['average_win']:.2f}")
    print(f"Average loss    : {metrics['average_loss']:.2f}")
    pf = metrics["profit_factor"]
    print(f"Profit factor   : {pf:.2f}" if pf is not None else "Profit factor   : N/A")
    print(f"Max drawdown    : {metrics['max_drawdown']:.2f}")
    for signal, stats in metrics["by_signal"].items():
        print(f"  {signal:<9}: {stats['trades']} trades, {stats['win_rate']:.1f}% win, P&L {stats['pnl']:.2f}")


if __name__ == "__main__":
    for symbol in config.SYMBOLS:
        final_capital, trades, equity_records = run_backtest(symbol)
        metrics = calculate_metrics(final_capital, trades, equity_records)
        print_results(symbol, metrics)
        save_results(symbol, trades, equity_records)
        print(f"\nSaved: {symbol}_backtest_trades.csv, {symbol}_equity_curve.csv")

    print(
        "\nDirectional backtest on the underlying only; option premiums (theta, IV) "
        "are not simulated. Synthetic-data results mean nothing for real trading."
    )
