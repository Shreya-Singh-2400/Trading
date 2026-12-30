"""
Data providers for NIFTY / BANKNIFTY market analysis.

DummyDataProvider:
    Generates one synthetic 1-minute market path per symbol and
    aggregates it into any timeframe. Also produces a synthetic
    option chain so the whole pipeline can be exercised offline.
    For testing the software only -- never for judging a strategy.

GrowwDataProvider:
    Real historical candles, expiries and option chains from the
    Groww Trading API (requires the paid Trading API subscription).

All timestamps are naive datetimes in IST.
"""

import math
import os
import threading
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import config


IST = ZoneInfo("Asia/Kolkata")

CANDLE_COLUMNS = ["timestamp", "open", "high", "low", "close", "volume"]


def now_ist() -> datetime:
    """Current time in IST as a naive datetime."""
    return datetime.now(IST).replace(tzinfo=None)


def _hhmm(value: str):
    hours, minutes = value.split(":")
    return int(hours), int(minutes)


# ============================================================
# BASE PROVIDER
# ============================================================

class BaseDataProvider:
    """
    Shared behaviour:
        get_history()       full fetched history for a timeframe (cached)
        close_times()       when each candle closes (for look-ahead-free slicing)
        get_candles()       completed candles up to now
        get_candles_asof()  completed candles up to a given time
        get_option_chain()  normalised option chain or None
    """

    name = "base"
    uses_real_clock = False

    def __init__(self, lookback_days=None):
        self.lookback_days = dict(config.GROWW_LOOKBACK_DAYS)
        if lookback_days:
            self.lookback_days.update(lookback_days)
        self._history = {}

    # ---- to be implemented by subclasses ----

    def _fetch_history(self, symbol_key: str, minutes: int) -> pd.DataFrame:
        raise NotImplementedError

    def now(self) -> datetime:
        return now_ist()

    def get_upcoming_expiries(self, symbol_key: str, need: int = 2) -> list:
        return []

    def get_option_chain(self, symbol_key: str, expiry=None):
        return None

    def get_previous_close(self, symbol_key: str):
        """Official previous-session close, or None if the source can't say."""
        return None

    def get_positions(self, symbol_key: str):
        """Open F&O positions on this index: list of dicts (see GrowwDataProvider)."""
        return []

    def get_option_ltp(self, trading_symbol: str):
        return None

    def get_balance(self):
        """Rupees available to buy options, or None if the source can't say."""
        return None

    def get_training_history(self, symbol_key, minutes=5, days=180):
        """Long history for the forecast model (synthetic data: whatever the generator holds)."""
        return self.get_history(symbol_key, minutes)

    def get_option_candles(self, symbol_key, expiry, strike, side, minutes=1):
        """Today's 1-minute candles of one option contract, or None."""
        return None

    def get_recent_5m(self, symbol_key, days=10):
        return self.get_history(symbol_key, 5) if symbol_key in config.SYMBOLS else None

    def get_option_quote(self, trading_symbol: str):
        """{"ltp": .., "ask": ..} for one option contract."""
        ltp = self.get_option_ltp(trading_symbol)
        return {"ltp": ltp, "ask": None}

    def place_option_buy(self, trading_symbol, quantity, price, product, reference):
        raise RuntimeError("Orders can only be placed with live Groww data (DATA_MODE=groww).")

    def place_option_sell(self, trading_symbol, quantity, price, product, reference):
        raise RuntimeError("Orders can only be placed with live Groww data (DATA_MODE=groww).")

    def get_stock_ltps(self, symbols):
        return {}

    def get_prev_close(self, symbol, today):
        return None

    def get_today_open(self, symbol, today):
        return None

    def fno_pnl_today(self):
        return None

    def get_live_prices(self, option_symbols, index_keys):
        """{"options": {symbol: ltp}, "index": {symbol_key: value}} in one or two quick calls."""
        return {"options": {s: self.get_option_ltp(s) for s in option_symbols}, "index": {}}

    def protect_position(self, trading_symbol, quantity, product, stop_trigger, target_price, reference):
        raise RuntimeError("Stop-loss orders need live Groww data (DATA_MODE=groww).")

    def cancel_protection(self, prot):
        raise RuntimeError("Stop-loss orders need live Groww data (DATA_MODE=groww).")

    def protection_status(self, prot):
        return None

    def move_protection(self, sym, prot, new_stop, reference):
        raise RuntimeError("Stop-loss orders need live Groww data (DATA_MODE=groww).")

    # ---- shared ----

    def get_history(self, symbol_key, minutes, refresh=False) -> pd.DataFrame:
        if symbol_key not in config.SYMBOLS:
            raise ValueError(f"Unknown symbol: {symbol_key}")

        key = (symbol_key, int(minutes))

        if refresh or key not in self._history:
            df = _clean_candles(self._fetch_history(symbol_key, int(minutes)))
            self._history[key] = df

        return self._history[key].copy()

    def close_times(self, df: pd.DataFrame, minutes: int) -> pd.Series:
        return pd.to_datetime(df["timestamp"]) + pd.Timedelta(minutes=minutes)

    def get_candles_asof(self, symbol_key, interval_minutes=None, end_time=None):
        if interval_minutes is None:
            interval_minutes = config.CANDLE_INTERVAL_MINUTES
        if end_time is None:
            raise ValueError("end_time is required for get_candles_asof()")

        df = self.get_history(symbol_key, interval_minutes)
        if df.empty:
            return df

        mask = self.close_times(df, interval_minutes) <= pd.Timestamp(end_time)
        limit = config.CANDLE_LIMITS.get(interval_minutes, 300)

        return df[mask].tail(limit).reset_index(drop=True)

    def get_candles(self, symbol_key, interval_minutes=None, refresh=True):
        """Completed candles up to now (the forming candle is dropped)."""
        if interval_minutes is None:
            interval_minutes = config.CANDLE_INTERVAL_MINUTES

        self.get_history(symbol_key, interval_minutes, refresh=refresh)

        return self.get_candles_asof(
            symbol_key, interval_minutes, end_time=self.now()
        )


_EXCHANGE_OF = {}      # contract -> "NSE" / "BSE", learnt from the positions Groww returns


def _exchange(trading_symbol):
    sym = str(trading_symbol)
    ex = _EXCHANGE_OF.get(sym)
    if ex:
        return ex
    return "BSE" if sym.startswith(("SENSEX", "BANKEX")) else "NSE"


def _ex_sym(trading_symbol):
    """'NSE_NIFTY26DEC25350PE' / 'BSE_SENSEX26D2482100PE' for get_ltp."""
    return f"{_exchange(trading_symbol)}_{trading_symbol}"


def _clean_candles(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or len(df) == 0:
        return pd.DataFrame(columns=CANDLE_COLUMNS)

    df = df.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"])

    for column in ["open", "high", "low", "close", "volume"]:
        if column not in df:
            df[column] = 0.0
        df[column] = pd.to_numeric(df[column], errors="coerce")

    df["volume"] = df["volume"].fillna(0)
    df = df.dropna(subset=["open", "high", "low", "close"])
    df = df.drop_duplicates(subset="timestamp", keep="last")
    df = df.sort_values("timestamp").reset_index(drop=True)

    return df


# ============================================================
# OPTION CHAIN NORMALISATION
# ============================================================

def normalise_option_chain(raw: dict, expiry, source: str) -> dict:
    """
    Convert Groww's option-chain payload
        {"underlying_ltp": ..., "strikes": {"24000": {"CE": {...}, "PE": {...}}}}
    into {"source", "expiry", "underlying_ltp", "rows": DataFrame}.
    """

    rows = []

    for strike, legs in (raw.get("strikes") or {}).items():
        row = {"strike": float(strike)}

        for side in ["CE", "PE"]:
            leg = (legs or {}).get(side) or {}
            greeks = leg.get("greeks") or {}
            prefix = side.lower()

            row[f"{prefix}_symbol"] = leg.get("trading_symbol")
            row[f"{prefix}_ltp"] = leg.get("ltp")
            row[f"{prefix}_oi"] = leg.get("open_interest")
            row[f"{prefix}_volume"] = leg.get("volume")
            row[f"{prefix}_delta"] = greeks.get("delta")
            row[f"{prefix}_iv"] = greeks.get("iv")
            row[f"{prefix}_theta"] = greeks.get("theta")

        rows.append(row)

    table = pd.DataFrame(rows)

    if not table.empty:
        table = table.sort_values("strike").reset_index(drop=True)
        numeric = [c for c in table.columns if not c.endswith("_symbol")]
        table[numeric] = table[numeric].apply(pd.to_numeric, errors="coerce")

    expiry_text = expiry.isoformat() if isinstance(expiry, date) else str(expiry)

    return {
        "source": source,
        "expiry": expiry_text,
        "underlying_ltp": raw.get("underlying_ltp"),
        "rows": table,
    }


# ============================================================
# DUMMY DATA PROVIDER
# ============================================================

class DummyDataProvider(BaseDataProvider):
    """
    Synthetic data for exercising the software end to end.

    Must NOT be used to evaluate whether a strategy is profitable.
    """

    name = "dummy"
    uses_real_clock = False

    BASE_MINUTES = 20 * 24 * 60  # 20 days of 1-minute data

    def __init__(self, lookback_days=None):
        super().__init__(lookback_days)

        self.seeds = {"NIFTY": 12345, "BANKNIFTY": 67890}
        self.base_prices = {"NIFTY": 24000, "BANKNIFTY": 51000}
        self.iv = {"NIFTY": 0.13, "BANKNIFTY": 0.16}

        self._end = pd.Timestamp(now_ist()).floor("min")
        self._base = {}

    def now(self) -> datetime:
        # Synthetic market "now" is fixed when the provider is created.
        return self._end.to_pydatetime()

    def _base_data(self, symbol_key):
        if symbol_key in self._base:
            return self._base[symbol_key]

        rng = np.random.default_rng(self.seeds[symbol_key])
        n = self.BASE_MINUTES
        base_price = self.base_prices[symbol_key]

        returns = rng.normal(0.0, 0.00035, size=n)
        closes = base_price * np.cumprod(1 + returns)

        opens = np.empty(n)
        opens[0] = base_price
        opens[1:] = closes[:-1]

        body_high = np.maximum(opens, closes)
        body_low = np.minimum(opens, closes)

        highs = body_high * (1 + rng.uniform(0.0001, 0.0006, size=n))
        lows = body_low * (1 - rng.uniform(0.0001, 0.0006, size=n))

        volumes = rng.integers(5_000, 50_000, size=n)

        timestamps = pd.date_range(
            end=self._end - pd.Timedelta(minutes=1),
            periods=n,
            freq="1min",
        )

        df = pd.DataFrame({
            "timestamp": timestamps,
            "open": opens,
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": volumes,
        })

        self._base[symbol_key] = df
        return df

    def _fetch_history(self, symbol_key, minutes):
        if minutes >= 1440:
            return self._daily(symbol_key)

        base = self._base_data(symbol_key).set_index("timestamp")

        aggregated = base.resample(f"{minutes}min").agg({
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
            "volume": "sum",
        }).dropna()

        return aggregated.reset_index()

    def get_upcoming_expiries(self, symbol_key, need=2):
        """Synthetic weekly Tuesday expiries."""
        first = self._end.normalize() + pd.Timedelta(days=(1 - self._end.weekday()) % 7 or 7)
        return [(first + pd.Timedelta(days=7 * i)).date() for i in range(max(need, 2))]

    def _daily(self, symbol_key):
        """About a year of synthetic daily candles ending yesterday."""
        rng = np.random.default_rng(self.seeds[symbol_key] + 7)
        days = pd.bdate_range(end=self._end.normalize() - pd.Timedelta(days=1), periods=280)
        closes = self.base_prices[symbol_key] * 0.9 * np.cumprod(1 + rng.normal(0.0004, 0.009, len(days)))
        closes *= self.base_prices[symbol_key] / closes[-1]  # end near the intraday price
        opens = np.r_[closes[0], closes[:-1]] * (1 + rng.normal(0.0003, 0.003, len(days)))  # overnight gaps
        spread = np.abs(rng.normal(0, 0.006, len(days))) * closes
        return pd.DataFrame({
            "timestamp": days,
            "open": opens,
            "high": np.maximum(opens, closes) + spread,
            "low": np.minimum(opens, closes) - spread,
            "close": closes,
            "volume": 0,
        })

    def get_positions(self, symbol_key):
        """A made-up position for previews when DEMO_POSITIONS=1 (dummy mode only)."""
        if not config.DEMO_POSITIONS:
            return []
        chain = self.get_option_chain(symbol_key)
        rows = chain["rows"]
        spot = float(chain["underlying_ltp"])
        row = rows.iloc[(rows["strike"] - spot).abs().argsort().iloc[0]]
        lot = config.SYMBOLS[symbol_key].get("lot_size", 75)
        return [{
            "trading_symbol": row["ce_symbol"],
            "quantity": lot,
            "net_price": round(float(row["ce_ltp"]) * 1.12, 2),
            "realised_pnl": 0.0,
            "product": "MIS",
        }]

    def get_balance(self):
        return config.DEMO_BALANCE or None

    def get_option_chain(self, symbol_key, expiry=None):
        """Black-Scholes synthetic chain around the last close. Labelled synthetic."""

        spot = float(self._base_data(symbol_key)["close"].iloc[-1])
        step = config.SYMBOLS[symbol_key]["strike_step"]
        sigma = self.iv[symbol_key]

        if expiry is None:
            expiry = self.get_upcoming_expiries(symbol_key)[0]
        expiry = pd.Timestamp(expiry).normalize() + pd.Timedelta(hours=15, minutes=30)
        days = max((expiry - self._end).total_seconds() / 86400, 0.25)
        t = days / 365.0
        r = 0.065

        rng = np.random.default_rng(self.seeds[symbol_key] + 1)
        atm = round(spot / step) * step

        strikes = {}
        for k in range(-15, 16):
            strike = atm + k * step
            ce, pe, ce_delta, pe_delta = _black_scholes(spot, strike, t, r, sigma)

            # OI peaks: puts below spot, calls above spot
            ce_oi = int(rng.integers(20_000, 60_000) * (1 + max(k, 0) * 0.3) / (1 + 0.15 * abs(k - 4)))
            pe_oi = int(rng.integers(20_000, 60_000) * (1 + max(-k, 0) * 0.3) / (1 + 0.15 * abs(k + 4)))

            strikes[str(int(strike))] = {
                "CE": {
                    "trading_symbol": f"{symbol_key}-SYN-{int(strike)}-CE",
                    "ltp": round(ce, 2),
                    "open_interest": ce_oi,
                    "volume": int(rng.integers(1_000, 100_000)),
                    "greeks": {"delta": round(ce_delta, 4), "iv": sigma * 100},
                },
                "PE": {
                    "trading_symbol": f"{symbol_key}-SYN-{int(strike)}-PE",
                    "ltp": round(pe, 2),
                    "open_interest": pe_oi,
                    "volume": int(rng.integers(1_000, 100_000)),
                    "greeks": {"delta": round(pe_delta, 4), "iv": sigma * 100},
                },
            }

        raw = {"underlying_ltp": round(spot, 2), "strikes": strikes}
        return normalise_option_chain(raw, expiry.date(), source="synthetic")


def _norm_cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _black_scholes(spot, strike, t, r, sigma):
    d1 = (math.log(spot / strike) + (r + sigma ** 2 / 2) * t) / (sigma * math.sqrt(t))
    d2 = d1 - sigma * math.sqrt(t)

    call = spot * _norm_cdf(d1) - strike * math.exp(-r * t) * _norm_cdf(d2)
    put = strike * math.exp(-r * t) * _norm_cdf(-d2) - spot * _norm_cdf(-d1)

    return max(call, 0.05), max(put, 0.05), _norm_cdf(d1), _norm_cdf(d1) - 1


# ============================================================
# GROWW DATA PROVIDER
# ============================================================

GROWW_INTERVAL_ATTRS = {
    1: ("CANDLE_INTERVAL_MIN_1", "1minute"),
    2: ("CANDLE_INTERVAL_MIN_2", "2minute"),
    3: ("CANDLE_INTERVAL_MIN_3", "3minute"),
    5: ("CANDLE_INTERVAL_MIN_5", "5minute"),
    10: ("CANDLE_INTERVAL_MIN_10", "10minute"),
    15: ("CANDLE_INTERVAL_MIN_15", "15minute"),
    30: ("CANDLE_INTERVAL_MIN_30", "30minute"),
    60: ("CANDLE_INTERVAL_HOUR_1", "1hour"),
    240: ("CANDLE_INTERVAL_HOUR_4", "4hour"),
    1440: ("CANDLE_INTERVAL_DAY", "1day"),
}


def _save_raw(name, data):
    """Keep the last raw reply from Groww in .cache/ (no keys or tokens are in it)."""
    try:
        import json
        from pathlib import Path
        d = Path(__file__).with_name(".cache")
        d.mkdir(exist_ok=True)
        (d / name).write_text(json.dumps(data, default=str, indent=1))
    except Exception:
        pass


def _open_avg_from_realised(row, open_qty, num):
    """
    Average price of the open quantity the way Groww shows it, from the position row alone: Groww's
    realised P&L is first-in first-out, so the cost of what was sold = sell value - realised P&L, and
    what's left of the buy cost belongs to the open lots. Works however many times you went in and out.
    None if the row doesn't have what's needed.
    """
    buy_q = num(row, "credit_quantity") + num(row, "carry_forward_credit_quantity")
    sell_q = num(row, "debit_quantity") + num(row, "carry_forward_debit_quantity")
    if open_qty <= 0 or sell_q <= 0 or "realised_pnl" not in row:
        return None
    buy_cost = (num(row, "credit_quantity") * num(row, "credit_price")
                + num(row, "carry_forward_credit_quantity") * num(row, "carry_forward_credit_price", "net_carry_forward_price"))
    sell_value = (num(row, "debit_quantity") * num(row, "debit_price")
                  + num(row, "carry_forward_debit_quantity") * num(row, "carry_forward_debit_price"))
    try:
        realised = float(row.get("realised_pnl"))
    except (TypeError, ValueError):
        return None
    left = buy_cost - (sell_value - realised)
    if not buy_q or left <= 0:
        return None
    avg = left / open_qty
    return round(avg, 2) if avg > 0 else None


def _fifo_open_avg(row, fills, open_qty, num):
    """
    Average price of the open quantity, first-in first-out: lots carried in from earlier days
    come first, then today's buys in time order; each sell closes the oldest lots.
    """
    lots = []
    cf_q = num(row, "carry_forward_credit_quantity") - num(row, "carry_forward_debit_quantity")
    if cf_q > 0:
        lots.append([cf_q, num(row, "carry_forward_credit_price", "net_carry_forward_price")])
    if not fills:
        return None
    for _, side, q, px in fills:
        if side == "BUY":
            lots.append([q, px])
        elif side == "SELL":
            while q > 0 and lots:
                take = min(q, lots[0][0])
                lots[0][0] -= take
                q -= take
                if lots[0][0] <= 0:
                    lots.pop(0)
    held = sum(l[0] for l in lots)
    if abs(held - open_qty) > 0.5 or held <= 0:
        return None          # order list doesn't explain the position: keep Groww's price
    return round(sum(l[0] * l[1] for l in lots) / held, 2)


class GrowwDataProvider(BaseDataProvider):
    """
    Real market data from the Groww Trading API.

    Authentication (first match wins), all read from .env:
        1. GROWW_TOTP_KEY + GROWW_TOTP_SECRET   TOTP flow, no daily approval (recommended)
        2. GROWW_API_KEY  + GROWW_API_SECRET    key/secret flow, needs daily approval in Groww
        3. GROWW_ACCESS_TOKEN                   a ready-made token (expires daily ~6 AM IST)
    """

    name = "groww"
    uses_real_clock = True

    def __init__(self, lookback_days=None):
        super().__init__(lookback_days)

        try:
            from growwapi import GrowwAPI
        except ImportError as exc:
            raise RuntimeError(
                "growwapi is not installed. Run: pip install growwapi pyotp"
            ) from exc

        self._GrowwAPI = GrowwAPI
        self.client = None
        self._authenticate()

    # --------------------------------------------------------
    # Auth
    # --------------------------------------------------------

    def _authenticate(self):
        GrowwAPI = self._GrowwAPI

        totp_key = os.getenv("GROWW_TOTP_KEY", "").strip()
        totp_secret = os.getenv("GROWW_TOTP_SECRET", "").strip()
        api_key = os.getenv("GROWW_API_KEY", "").strip()
        api_secret = os.getenv("GROWW_API_SECRET", "").strip()
        token = (
            os.getenv("GROWW_ACCESS_TOKEN", "").strip()
            or os.getenv("GROWW_API_AUTH_TOKEN", "").strip()
        )

        try:
            if totp_key and totp_secret:
                try:
                    import pyotp
                except ImportError as exc:
                    raise RuntimeError("pyotp is required for TOTP login: pip install pyotp") from exc

                code = pyotp.TOTP(totp_secret.replace(" ", "")).now()
                token = GrowwAPI.get_access_token(api_key=totp_key, totp=code)

            elif api_key and api_secret:
                token = GrowwAPI.get_access_token(api_key=api_key, secret=api_secret)

            elif not token:
                raise RuntimeError(
                    "No Groww credentials found. Set GROWW_TOTP_KEY and GROWW_TOTP_SECRET "
                    "(recommended), or GROWW_API_KEY and GROWW_API_SECRET, or "
                    "GROWW_ACCESS_TOKEN in your .env file."
                )

        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(f"Groww login failed: {exc}") from exc

        if isinstance(token, dict):
            token = token.get("token") or token.get("access_token") or token.get("accessToken")

        if not token:
            raise RuntimeError("Groww login returned no access token.")

        self.client = GrowwAPI(token)

    # Orders are never held back by the pacing below (Groww limits them separately)
    _ORDER_METHODS = {"place_order", "modify_order", "cancel_order", "create_smart_order",
                      "modify_smart_order", "cancel_smart_order"}

    def _pace(self):
        """
        Keep data calls under Groww's limits (live data 10/s and 300/min; we stay at 8/s and 240/min),
        shared by every thread: the 3-second position loop, the background analysis and model training.
        Waits a little when needed instead of letting Groww answer 'Rate limit has breached'.
        """
        lock = self.__dict__.setdefault("_pace_lock", threading.Lock())
        while True:
            with lock:
                now = time.time()
                calls = self.__dict__.setdefault("_pace_calls", [])
                calls[:] = [t for t in calls if now - t < 60]
                last_sec = sum(1 for t in calls if now - t < 1)
                if last_sec < 8 and len(calls) < 240:
                    calls.append(now)
                    return
                wait = 0.15 if last_sec >= 8 else max(60 - (now - calls[0]), 0.2)
            time.sleep(min(wait, 2.0))

    def _call(self, method, **kwargs):
        """Call an SDK method, re-authenticating once if the token has expired and
        backing off briefly if Groww says the rate limit was hit."""

        busy = 0
        for attempt in range(5):
            if method not in self._ORDER_METHODS:
                self._pace()
            t0 = time.time()
            try:
                out = getattr(self.client, method)(**kwargs)
                if time.time() - t0 >= 1:
                    import timing
                    timing.note(f"Groww {method}", time.time() - t0)
                return out
            except Exception as exc:
                text = f"{type(exc).__name__} {exc}".lower()
                if ("rate limit" in text or "429" in text or "too many" in text) and busy < 3:
                    busy += 1
                    time.sleep(1.5 * busy)      # 1.5 s, 3 s, 4.5 s
                    continue
                auth_problem = any(
                    word in text
                    for word in ["auth", "token", "401", "unauthor", "expired"]
                )

                if attempt == 0 and auth_problem:
                    self._authenticate()
                    continue

                if "registered ip" in text or "register your ip" in text:
                    raise RuntimeError(
                        "Groww only accepts API orders from a registered static IP, and this laptop's "
                        "internet address isn't registered. Place this order in the Groww app for now; "
                        "to fix it, see docs/static-ip-setup.md (register the IP at groww.in/trade-api/api-keys)."
                    ) from exc

                if "forbidden" in text or "403" in text:
                    raise RuntimeError(
                        f"Groww refused {method}: {exc}. Market data needs an active "
                        "Trading API subscription."
                    ) from exc

                raise RuntimeError(f"Groww {method} failed: {exc}") from exc

    def _const(self, name, fallback):
        return getattr(self.client, name, None) or getattr(self._GrowwAPI, name, None) or fallback

    # --------------------------------------------------------
    # Candles
    # --------------------------------------------------------

    def _interval(self, minutes):
        if minutes not in GROWW_INTERVAL_ATTRS:
            raise ValueError(f"Groww does not support a {minutes}-minute candle interval.")
        attr, fallback = GROWW_INTERVAL_ATTRS[minutes]
        return self._const(attr, fallback)

    def _fetch_history(self, symbol_key, minutes):
        sym = config.SYMBOLS[symbol_key]

        days = self.lookback_days.get(minutes, 30)
        max_days = config.GROWW_MAX_DAYS_PER_REQUEST.get(minutes, 30)

        end = now_ist()
        start = end - timedelta(days=days)

        rows = []
        chunk_start = start

        while chunk_start < end:
            chunk_end = min(chunk_start + timedelta(days=max_days), end)

            response = self._call(
                "get_historical_candles",
                exchange=self._const("EXCHANGE_NSE", "NSE"),
                segment=self._const("SEGMENT_CASH", "CASH"),
                groww_symbol=sym["groww_symbol"],
                start_time=chunk_start.strftime("%Y-%m-%d %H:%M:%S"),
                end_time=chunk_end.strftime("%Y-%m-%d %H:%M:%S"),
                candle_interval=self._interval(minutes),
            )

            rows.extend((response or {}).get("candles") or [])

            chunk_start = chunk_end
            if chunk_start < end:
                time.sleep(0.3)  # be gentle with rate limits

        df = _groww_candles_to_df(rows)
        # Intraday candles: keep the 09:15-15:30 session only. Daily candles
        # carry a date-only timestamp, so they skip this filter.
        return df if minutes >= 1440 else _session_only(df)

    def get_training_history(self, symbol_key, minutes=5, days=180):
        """
        Long candle history for training the forecast model: fetched in chunks;
        chunks Groww can't serve (older than it keeps) are skipped, not fatal.
        Works for the indices and for the extra series in config.AUX_SYMBOLS (India VIX).
        """
        sym = config.SYMBOLS.get(symbol_key) or config.AUX_SYMBOLS[symbol_key]
        max_days = config.GROWW_MAX_DAYS_PER_REQUEST.get(minutes, 30)
        end = now_ist()
        chunk_start = end - timedelta(days=days)
        rows = []
        while chunk_start < end:
            chunk_end = min(chunk_start + timedelta(days=max_days), end)
            try:
                response = self._call(
                    "get_historical_candles",
                    exchange=self._const("EXCHANGE_NSE", "NSE"),
                    segment=self._const("SEGMENT_CASH", "CASH"),
                    groww_symbol=sym["groww_symbol"],
                    start_time=chunk_start.strftime("%Y-%m-%d %H:%M:%S"),
                    end_time=chunk_end.strftime("%Y-%m-%d %H:%M:%S"),
                    candle_interval=self._interval(minutes),
                )
                rows.extend((response or {}).get("candles") or [])
            except Exception:
                pass
            chunk_start = chunk_end
            time.sleep(0.3)
        return _clean_candles(_session_only(_groww_candles_to_df(rows)))

    def get_recent_5m(self, symbol_key, days=10):
        """Last ~10 days of 5-minute candles of an index or extra series, cached 55 s (forecast inputs)."""
        cache = self.__dict__.setdefault("_recent5", {})
        hit = cache.get(symbol_key)
        if hit and time.time() - hit[0] < 55:
            return hit[1]
        df = self.get_training_history(symbol_key, 5, days)
        cache[symbol_key] = (time.time(), df)
        return df

    def get_option_candles(self, symbol_key, expiry, strike, side, minutes=1):
        """
        Today's candles of one option contract (completed ones only), cached for
        50 s. Groww symbol format: NSE-NIFTY-30Dec26-25800-CE.
        """
        exp = pd.Timestamp(expiry)
        strike_txt = f"{int(strike)}" if float(strike).is_integer() else f"{strike:g}"
        gsym = f"NSE-{config.SYMBOLS[symbol_key]['trading_symbol']}-{exp:%d%b%y}-{strike_txt}-{side}"

        cache = self.__dict__.setdefault("_opt_candles", {})
        hit = cache.get((gsym, minutes))
        if hit and time.time() - hit[0] < 50:
            return hit[1]

        end = now_ist()
        start = end.replace(hour=9, minute=15, second=0, microsecond=0)
        if end <= start:
            return None
        response = self._call(
            "get_historical_candles",
            exchange=self._const("EXCHANGE_NSE", "NSE"),
            segment=self._const("SEGMENT_FNO", "FNO"),
            groww_symbol=gsym,
            start_time=start.strftime("%Y-%m-%d %H:%M:%S"),
            end_time=end.strftime("%Y-%m-%d %H:%M:%S"),
            candle_interval=self._interval(minutes),
        )
        df = _session_only(_groww_candles_to_df((response or {}).get("candles") or []))
        if len(df):
            # drop the candle still forming
            df = df[pd.to_datetime(df["timestamp"]) + pd.Timedelta(minutes=minutes) <= pd.Timestamp(end).tz_localize(None)]
        cache[(gsym, minutes)] = (time.time(), df)
        return df

    def close_times(self, df, minutes):
        # The last candle of a session closes at market close, not at
        # timestamp + interval (e.g. the 15:15 hourly candle ends at 15:30).
        timestamps = pd.to_datetime(df["timestamp"])
        nominal = timestamps + pd.Timedelta(minutes=minutes)

        close_h, close_m = _hhmm(config.MARKET_CLOSE)
        session_end = timestamps.dt.normalize() + pd.Timedelta(hours=close_h, minutes=close_m)

        return nominal.where(nominal <= session_end, session_end)

    # --------------------------------------------------------
    # Options
    # --------------------------------------------------------

    def get_upcoming_expiries(self, symbol_key, need=2):
        """
        Upcoming expiries, nearest first. Asks for the current month and,
        only if it has fewer than `need`, for next month too. Groww may
        refuse a future year/month (e.g. January from December); that is
        only an error when nothing upcoming was found at all.
        """

        sym = config.SYMBOLS[symbol_key]
        now = now_ist()
        today = now.date()

        close_h, close_m = _hhmm(config.MARKET_CLOSE)
        after_close = (now.hour, now.minute) >= (close_h, close_m)

        def fetch(year, month):
            response = self._call(
                "get_expiries",
                exchange=self._const("EXCHANGE_NSE", "NSE"),
                underlying_symbol=sym["trading_symbol"],
                year=year,
                month=month,
            )
            return (response or {}).get("expiries") or []

        def upcoming(expiries):
            result = set()
            for text in expiries:
                try:
                    expiry = datetime.strptime(str(text)[:10], "%Y-%m-%d").date()
                except ValueError:
                    continue
                if expiry > today or (expiry == today and not after_close):
                    result.add(expiry)
            return result

        found = upcoming(fetch(today.year, today.month))

        if len(found) < need:
            next_month = (today.replace(day=1) + timedelta(days=32)).replace(day=1)
            try:
                found |= upcoming(fetch(next_month.year, next_month.month))
            except RuntimeError as exc:
                if not found:
                    raise RuntimeError(
                        f"No upcoming {symbol_key} expiry left this month, and Groww "
                        f"refused next month's list ({exc})."
                    ) from exc

        if not found:
            raise RuntimeError(f"No upcoming expiry found for {symbol_key}.")

        return sorted(found)

    def get_previous_close(self, symbol_key):
        """
        Yesterday's official close from Groww's live quote
        (last_price - day_change), which is what the Groww app shows. The
        last 1-minute candle of the previous session can differ, because the
        index's official close is calculated after trading ends.
        """

        sym = config.SYMBOLS[symbol_key]
        quote = self._call(
            "get_quote",
            exchange=self._const("EXCHANGE_NSE", "NSE"),
            segment=self._const("SEGMENT_CASH", "CASH"),
            trading_symbol=sym["trading_symbol"],
        ) or {}

        last, change = quote.get("last_price"), quote.get("day_change")
        if isinstance(last, (int, float)) and isinstance(change, (int, float)):
            return round(float(last) - float(change), 2)
        return None

    def get_positions(self, symbol_key):
        """
        Open F&O positions whose contract is on this index (e.g. NIFTY26D1525850CE
        for NIFTY, not BANKNIFTY or NIFTYNXT50). Quantity is in units; positive
        = bought, negative = sold.
        """

        import re

        response = self._call(
            "get_positions_for_user",
            segment=self._const("SEGMENT_FNO", "FNO"),
        ) or {}

        rows = response.get("positions") if isinstance(response, dict) else response
        pattern = re.compile(rf"^{config.SYMBOLS[symbol_key]['trading_symbol']}\d")
        _save_raw("positions_raw.json", rows)      # for checking against the Groww app if numbers differ
        self._last_rows = list(rows or [])
        for r in self._last_rows:               # SENSEX / BANKEX contracts trade on BSE, not NSE
            if r.get("trading_symbol") and r.get("exchange"):
                _EXCHANGE_OF[str(r["trading_symbol"])] = str(r["exchange"]).upper()

        def num(row, *keys):
            for k in keys:
                v = row.get(k)
                if isinstance(v, (int, float)):
                    return float(v)
                try:
                    return float(v)
                except (TypeError, ValueError):
                    continue
            return 0.0

        out, fills = [], None
        for row in rows or []:
            symbol = str(row.get("trading_symbol") or "")
            if not pattern.match(symbol):
                continue
            # Net open quantity = everything bought (today + carried in) minus everything sold.
            # Groww's own "quantity" can be the gross bought quantity when you bought, sold and
            # bought again in the same day, which doubled the position here.
            buy_q = num(row, "credit_quantity") + num(row, "carry_forward_credit_quantity")
            sell_q = num(row, "debit_quantity") + num(row, "carry_forward_debit_quantity")
            has_split = any(k in row for k in ("credit_quantity", "debit_quantity"))
            qty = (buy_q - sell_q) if has_split else num(row, "quantity")
            if not qty:
                continue
            avg = num(row, "net_price")
            if has_split and sell_q > 0 and qty > 0:
                # Part was sold earlier: average price of the lots still open (first-in, first-out),
                # the way the Groww app shows it
                avg2 = _open_avg_from_realised(row, qty, num)
                if avg2 is None:
                    if fills is None:
                        fills = self._today_fills()
                    avg2 = _fifo_open_avg(row, fills.get(symbol) or [], qty, num)
                avg = avg2 or avg
            out.append({
                "trading_symbol": symbol,
                "quantity": float(qty),
                "net_price": float(avg),
                "realised_pnl": num(row, "realised_pnl"),
                "product": row.get("product"),
            })
        return out

    def fno_pnl_today(self):
        """
        Today's F&O P&L across ALL contracts (NIFTY, BANKNIFTY, closed and open), like the
        'Overall P&L' at the top of Groww's F&O positions: realised on closed lots + open lots
        marked at the live price. Before charges. None if positions couldn't be read.
        """
        rows = getattr(self, "_last_rows", None)
        if rows is None:
            return None

        def num(row, *keys):
            for k in keys:
                try:
                    return float(row.get(k))
                except (TypeError, ValueError):
                    continue
            return 0.0

        fills = None
        realised, open_rows = 0.0, []
        for row in rows:
            sym = str(row.get("trading_symbol") or "")
            realised += num(row, "realised_pnl")
            has_split = any(k in row for k in ("credit_quantity", "debit_quantity"))
            buy_q = num(row, "credit_quantity") + num(row, "carry_forward_credit_quantity")
            sell_q = num(row, "debit_quantity") + num(row, "carry_forward_debit_quantity")
            qty = (buy_q - sell_q) if has_split else num(row, "quantity")
            if qty:
                avg = num(row, "net_price")
                if has_split and sell_q > 0 and qty > 0:
                    avg2 = _open_avg_from_realised(row, qty, num)
                    if avg2 is None:
                        if fills is None:
                            fills = self._today_fills()
                        avg2 = _fifo_open_avg(row, fills.get(sym) or [], qty, num)
                    avg = avg2 or avg
                open_rows.append((sym, qty, avg))
        unrealised, priced, ltps = 0.0, True, {}
        if open_rows:
            try:
                r = self._call("get_ltp", segment=self._const("SEGMENT_FNO", "FNO"),
                               exchange_trading_symbols=tuple(_ex_sym(s) for s, _, _ in open_rows)) or {}
            except Exception:
                r = {}
            for sym, qty, avg in open_rows:
                ltp = r.get(_ex_sym(sym))
                if not isinstance(ltp, (int, float)):
                    try:
                        ltp = self.get_option_ltp(sym)
                    except Exception:
                        ltp = None
                if isinstance(ltp, (int, float)) and ltp > 0:
                    unrealised += (ltp - avg) * qty
                    ltps[sym] = float(ltp)
                else:
                    priced = False
        return {"total": round(realised + unrealised, 2), "realised": round(realised, 2),
                "open": round(unrealised, 2), "open_count": len(open_rows), "complete": priced,
                "open_rows": [[s, q, a] for s, q, a in open_rows], "open_ltp": ltps,
                "products": {str(r.get("trading_symbol")): r.get("product") for r in rows}}

    def _today_fills(self):
        """Today's executed F&O orders by contract: [(time, 'BUY'/'SELL', qty, price), ...]."""
        out = {}
        try:
            r = self._call("get_order_list", segment=self._const("SEGMENT_FNO", "FNO"), page=0, page_size=100) or {}
        except Exception:
            return out
        orders = r.get("order_list") if isinstance(r, dict) else r
        for o in orders or []:
            status = str(o.get("order_status") or "").upper()
            q = o.get("filled_quantity") or (o.get("quantity") if status in ("EXECUTED", "COMPLETED") else 0)
            px = o.get("average_fill_price") or o.get("price")
            if not q or not px or status not in ("EXECUTED", "COMPLETED", "PARTIALLY_EXECUTED"):
                continue
            when = str(o.get("exchange_time") or o.get("created_at") or o.get("trade_date") or "")
            side = str(o.get("transaction_type") or "").upper()
            out.setdefault(str(o.get("trading_symbol")), []).append((when, side, float(q), float(px)))
        for v in out.values():
            v.sort()
        return out

    def get_option_ltp(self, trading_symbol):
        quote = self._call(
            "get_quote",
            exchange=self._const(f"EXCHANGE_{_exchange(trading_symbol)}", _exchange(trading_symbol)),
            segment=self._const("SEGMENT_FNO", "FNO"),
            trading_symbol=trading_symbol,
        ) or {}
        ltp = quote.get("last_price")
        return float(ltp) if isinstance(ltp, (int, float)) and ltp > 0 else None

    def get_nearest_expiry(self, symbol_key):
        return self.get_upcoming_expiries(symbol_key, need=1)[0]

    def get_balance(self):
        """F&O 'option buy' balance from Groww, in rupees."""
        response = self._call("get_available_margin_details") or {}
        fno = response.get("fno_margin_details") or {}
        value = fno.get("option_buy_balance_available")
        return float(value) if isinstance(value, (int, float)) else None

    def get_option_quote(self, trading_symbol):
        quote = self._call(
            "get_quote",
            exchange=self._const(f"EXCHANGE_{_exchange(trading_symbol)}", _exchange(trading_symbol)),
            segment=self._const("SEGMENT_FNO", "FNO"),
            trading_symbol=trading_symbol,
        ) or {}
        ltp = quote.get("last_price")
        ask = quote.get("offer_price")
        bid = quote.get("bid_price")
        return {
            "bid": float(bid) if isinstance(bid, (int, float)) and bid > 0 else None,
            "ltp": float(ltp) if isinstance(ltp, (int, float)) and ltp > 0 else None,
            "ask": float(ask) if isinstance(ask, (int, float)) and ask > 0 else None,
        }

    def place_option_buy(self, trading_symbol, quantity, price, product, reference):
        """One BUY LIMIT order on NSE F&O. Returns Groww's response (order id, status)."""
        return self._limit_order("BUY", trading_symbol, quantity, price, product, reference)

    def place_option_sell(self, trading_symbol, quantity, price, product, reference):
        """One SELL LIMIT order on NSE F&O, used only to close a bought position."""
        return self._limit_order("SELL", trading_symbol, quantity, price, product, reference)

    def _limit_order(self, side, trading_symbol, quantity, price, product, reference):
        products = {"NRML": self._const("PRODUCT_NRML", "NRML"), "MIS": self._const("PRODUCT_MIS", "MIS")}
        if str(product).upper() not in products:
            raise RuntimeError(f"Unknown product type {product!r}; place this order in the Groww app.")
        product_const = products[str(product).upper()]
        sides = {"BUY": self._const("TRANSACTION_TYPE_BUY", "BUY"), "SELL": self._const("TRANSACTION_TYPE_SELL", "SELL")}
        return self._call(
            "place_order",
            trading_symbol=trading_symbol,
            quantity=int(quantity),
            validity=self._const("VALIDITY_DAY", "DAY"),
            exchange=self._const("EXCHANGE_NSE", "NSE"),
            segment=self._const("SEGMENT_FNO", "FNO"),
            product=product_const,
            order_type=self._const("ORDER_TYPE_LIMIT", "LIMIT"),
            transaction_type=sides[side],
            price=float(price),
            order_reference_id=reference,
        ) or {}

    # ---- any instrument: MCX commodities, F&O stocks (Commodities / Stocks sections) ----

    def candles(self, exchange, segment, groww_symbol, minutes, days):
        """Completed candles of any instrument (exchange 'NSE'/'MCX', segment 'CASH'/'FNO'/'COMMODITY')."""
        end = now_ist()
        r = self._call(
            "get_historical_candles",
            exchange=self._const(f"EXCHANGE_{exchange}", exchange),
            segment=self._const(f"SEGMENT_{segment}", segment),
            groww_symbol=groww_symbol,
            start_time=(end - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S"),
            end_time=end.strftime("%Y-%m-%d %H:%M:%S"),
            candle_interval=self._interval(minutes),
        ) or {}
        return _clean_candles(_groww_candles_to_df(r.get("candles") or []))

    def _feed_on(self):
        """Start Groww's live price stream (in the background) while a market is open; True when it's up."""
        import live_feed
        t = now_ist()
        if self.client is not None and t.weekday() < 5 and (9, 0) <= (t.hour, t.minute) < (23, 30):
            live_feed.start(self.client)
        return live_feed.alive()

    def ltps(self, segment, exchange, trading_symbols):
        """{trading_symbol: last price} for any segment: from the live stream where it has them, else read (50 per call)."""
        out = {}
        syms = list(trading_symbols)
        if syms and self._feed_on():
            import live_feed
            live_feed.want(exchange, segment, syms)
            for s_ in syms:
                v = live_feed.price(exchange, segment, s_)
                if v:
                    out[s_] = v
            syms = [s_ for s_ in syms if s_ not in out]
        for i in range(0, len(syms), 50):
            part = syms[i:i + 50]
            r = self._call("get_ltp", segment=self._const(f"SEGMENT_{segment}", segment),
                           exchange_trading_symbols=tuple(f"{exchange}_{s}" for s in part)) or {}
            for s_ in part:
                v = r.get(f"{exchange}_{s_}")
                if isinstance(v, (int, float)) and v > 0:
                    out[s_] = float(v)
        return out

    def segment_positions(self, segment):
        """Open positions in one segment ('CASH' stocks, 'FNO' all contracts, 'COMMODITY' MCX):
        [{trading_symbol, exchange, quantity (+ bought / - sold), avg, realised, product}]."""
        r = self._call("get_positions_for_user", segment=self._const(f"SEGMENT_{segment}", segment)) or {}
        rows = r.get("positions") if isinstance(r, dict) else r

        def num(row, *keys):
            for k in keys:
                try:
                    return float(row.get(k))
                except (TypeError, ValueError):
                    continue
            return 0.0

        out = []
        for row in rows or []:
            sym = str(row.get("trading_symbol") or "")
            has_split = any(k in row for k in ("credit_quantity", "debit_quantity"))
            buy_q = num(row, "credit_quantity") + num(row, "carry_forward_credit_quantity")
            sell_q = num(row, "debit_quantity") + num(row, "carry_forward_debit_quantity")
            qty = (buy_q - sell_q) if has_split else num(row, "quantity")
            if not sym or not qty:
                continue
            avg = num(row, "net_price")
            if has_split and sell_q > 0 and qty > 0:
                avg2 = _open_avg_from_realised(row, qty, num)
                if avg2 is None and segment == "FNO":
                    try:
                        avg2 = _fifo_open_avg(row, self._today_fills().get(sym) or [], qty, num)
                    except Exception:
                        avg2 = None
                avg = avg2 or avg
            if not avg:   # sold short: the sell price is the entry
                avg = num(row, "debit_price", "credit_price")
            out.append({"trading_symbol": sym, "exchange": str(row.get("exchange") or "").upper(),
                         "quantity": qty, "avg": avg, "realised": num(row, "realised_pnl"),
                         "product": row.get("product")})
        return out

    def ohlc(self, segment, exchange, trading_symbols):
        """{trading_symbol: {"open", "high", "low", "close"}} for today, 50 per call (Groww's OHLC call)."""
        out = {}
        syms = list(trading_symbols)
        for i in range(0, len(syms), 50):
            part = syms[i:i + 50]
            r = self._call("get_ohlc", segment=self._const(f"SEGMENT_{segment}", segment),
                           exchange_trading_symbols=tuple(f"{exchange}_{s}" for s in part)) or {}
            for s_ in part:
                v = r.get(f"{exchange}_{s_}")
                if isinstance(v, str):
                    try:
                        import ast
                        v = ast.literal_eval(v)
                    except (ValueError, SyntaxError):
                        v = None
                if isinstance(v, dict):
                    out[s_] = {k: float(v[k]) for k in ("open", "high", "low", "close")
                               if isinstance(v.get(k), (int, float))}
        return out

    # ---- index stocks (market movers / breadth) ----

    def get_stock_ltps(self, symbols):
        """Last price of NSE stocks, 50 per call."""
        out = {}
        for i in range(0, len(symbols), 50):
            part = symbols[i:i + 50]
            r = self._call("get_ltp", segment=self._const("SEGMENT_CASH", "CASH"),
                           exchange_trading_symbols=tuple(f"NSE_{s}" for s in part)) or {}
            for s in part:
                v = r.get(f"NSE_{s}")
                if isinstance(v, (int, float)) and v > 0:
                    out[s] = float(v)
        return out

    def get_today_open(self, symbol, today):
        """Today's opening price of an NSE stock (set by the pre-open session), from today's 1-min candles."""
        start = pd.Timestamp(f"{str(today)[:10]} 09:15:00")
        r = self._call(
            "get_historical_candles",
            exchange=self._const("EXCHANGE_NSE", "NSE"),
            segment=self._const("SEGMENT_CASH", "CASH"),
            groww_symbol=f"NSE-{symbol}",
            start_time=start.strftime("%Y-%m-%d %H:%M:%S"),
            end_time=(start + pd.Timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S"),
            candle_interval=self._interval(1),
        ) or {}
        df = _groww_candles_to_df(r.get("candles") or [])
        if df is None or not len(df):
            return None
        return float(df["open"].iloc[0])

    def get_prev_close(self, symbol, today):
        """Previous trading day's close of an NSE stock (daily candles of the last 10 days)."""
        end = now_ist()
        r = self._call(
            "get_historical_candles",
            exchange=self._const("EXCHANGE_NSE", "NSE"),
            segment=self._const("SEGMENT_CASH", "CASH"),
            groww_symbol=f"NSE-{symbol}",
            start_time=(end - timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S"),
            end_time=end.strftime("%Y-%m-%d %H:%M:%S"),
            candle_interval=self._interval(1440),
        ) or {}
        df = _groww_candles_to_df(r.get("candles") or [])
        if df is None or not len(df):
            return None
        df = df[pd.to_datetime(df["timestamp"]).dt.date.astype(str) < str(today)[:10]]
        return float(df["close"].iloc[-1]) if len(df) else None

    # ---- live prices (fast loop) ----

    def get_live_prices(self, option_symbols, index_keys):
        """Last prices of option contracts and indices: from the live stream where it has them, else read
        (up to 50 per call, Groww live-data limit 10/s)."""
        out = {"options": {}, "index": {}}
        if self._feed_on():
            import live_feed
            for s in option_symbols or []:
                ex = _exchange(s)
                live_feed.want(ex, "FNO", [s])
                v = live_feed.price(ex, "FNO", s)
                if v:
                    out["options"][s] = v
            for k in index_keys or []:
                n = config.SYMBOLS[k]["trading_symbol"]
                live_feed.want("NSE", "CASH", [n], kind="index")
                v = live_feed.price("NSE", "CASH", n, kind="index")
                if v:
                    out["index"][k] = v
            option_symbols = [s for s in option_symbols or [] if s not in out["options"]]
            index_keys = [k for k in index_keys or [] if k not in out["index"]]
        if option_symbols:
            try:
                r = self._call("get_ltp", segment=self._const("SEGMENT_FNO", "FNO"),
                               exchange_trading_symbols=tuple(_ex_sym(s) for s in option_symbols)) or {}
                for s in option_symbols:
                    v = r.get(_ex_sym(s))
                    if isinstance(v, (int, float)) and v > 0:
                        out["options"][s] = float(v)
            except Exception:
                pass
            for s in option_symbols:            # fallback: one quote each
                if s not in out["options"]:
                    try:
                        q = self.get_option_quote(s)
                        if q.get("ltp"):
                            out["options"][s] = q["ltp"]
                    except Exception:
                        pass
        if index_keys:
            names = {k: config.SYMBOLS[k]["trading_symbol"] for k in index_keys}
            try:
                r = self._call("get_ltp", segment=self._const("SEGMENT_CASH", "CASH"),
                               exchange_trading_symbols=tuple(f"NSE_{n}" for n in names.values())) or {}
                for k, n in names.items():
                    v = r.get(f"NSE_{n}")
                    if isinstance(v, (int, float)) and v > 0:
                        out["index"][k] = float(v)
            except Exception:
                pass
        return out

    # ---- stop-loss protection held at Groww ----

    def protect_position(self, trading_symbol, quantity, product, stop_trigger, target_price, reference):
        """
        Protect a bought option at the broker, so it works even if this dashboard stops:
          NRML -> OCO smart order: stop-loss (SL-M at stop_trigger) + target (LIMIT at target_price);
                  whichever fills first cancels the other.
          MIS  -> a plain SELL SL-M order at stop_trigger (Groww's F&O OCO needs NRML).
        Returns {"kind": "OCO"|"SL", "id": ..., "stop": .., "target": ..}.
        """
        product = str(product).upper()
        stop_s, tgt_s = f"{stop_trigger:.2f}", (f"{target_price:.2f}" if target_price else None)
        if product == "NRML" and tgt_s:
            r = self._call(
                "create_smart_order",
                smart_order_type=self._const("SMART_ORDER_TYPE_OCO", "OCO"),
                reference_id=reference,
                segment=self._const("SEGMENT_FNO", "FNO"),
                trading_symbol=trading_symbol,
                quantity=int(quantity),
                net_position_quantity=int(quantity),
                transaction_type=self._const("TRANSACTION_TYPE_SELL", "SELL"),
                product_type=self._const("PRODUCT_NRML", "NRML"),
                exchange=self._const("EXCHANGE_NSE", "NSE"),
                duration=self._const("VALIDITY_DAY", "DAY"),
                target={"trigger_price": tgt_s, "order_type": self._const("ORDER_TYPE_LIMIT", "LIMIT"), "price": tgt_s},
                stop_loss={"trigger_price": stop_s,
                           "order_type": self._const("ORDER_TYPE_STOP_LOSS_MARKET", "SL_M"), "price": None},
            ) or {}
            return {"kind": "OCO", "id": r.get("smart_order_id"), "status": r.get("status"),
                    "stop": float(stop_s), "target": float(tgt_s), "quantity": int(quantity), "product": product}
        if product not in ("MIS", "NRML"):
            raise RuntimeError(f"Unknown product type {product!r}; set the stop-loss in the Groww app.")
        r = self._call(
            "place_order",
            trading_symbol=trading_symbol,
            quantity=int(quantity),
            validity=self._const("VALIDITY_DAY", "DAY"),
            exchange=self._const("EXCHANGE_NSE", "NSE"),
            segment=self._const("SEGMENT_FNO", "FNO"),
            product=self._const(f"PRODUCT_{product}", product),
            order_type=self._const("ORDER_TYPE_STOP_LOSS_MARKET", "SL_M"),
            transaction_type=self._const("TRANSACTION_TYPE_SELL", "SELL"),
            price=0,
            trigger_price=float(stop_s),
            order_reference_id=reference,
        ) or {}
        return {"kind": "SL", "id": r.get("groww_order_id"), "status": r.get("order_status"),
                "stop": float(stop_s), "target": None, "quantity": int(quantity), "product": product}

    def cancel_protection(self, prot):
        if prot["kind"] in ("OCO", "GTT"):      # GTT: a stop-loss set in the Groww app
            return self._call("cancel_smart_order", segment=self._const("SEGMENT_FNO", "FNO"),
                              smart_order_type=self._const(f"SMART_ORDER_TYPE_{prot['kind']}", prot["kind"]),
                              smart_order_id=prot["id"]) or {}
        return self._call("cancel_order", segment=self._const("SEGMENT_FNO", "FNO"),
                          groww_order_id=prot["id"]) or {}

    def move_protection(self, sym, prot, new_stop, reference):
        """
        Raise the stop of an existing protection.
          SL  -> modify_order (same order, new trigger): never leaves the position unprotected.
          OCO -> cancel, then create again with the new stop (Groww's advice for OCO changes).
                 If the new one fails, the old values are tried again so the position isn't left bare.
        """
        if prot["kind"] == "SL":
            self._call("modify_order", groww_order_id=prot["id"], segment=self._const("SEGMENT_FNO", "FNO"),
                       quantity=int(prot["quantity"]),
                       order_type=self._const("ORDER_TYPE_STOP_LOSS_MARKET", "SL_M"),
                       price=0, trigger_price=float(f"{new_stop:.2f}"))
            return dict(prot, stop=float(f"{new_stop:.2f}"))
        self.cancel_protection(prot)
        try:
            return self.protect_position(sym, prot["quantity"], prot["product"], new_stop, prot.get("target"), reference)
        except Exception:
            self.protect_position(sym, prot["quantity"], prot["product"], prot["stop"], prot.get("target"),
                                  reference[:-1] + "R")
            raise

    def external_stops(self):
        """
        Stop-losses at Groww that weren't placed from this dashboard (e.g. a TSL or SL set in the
        Groww app): {trading_symbol: {"stop", "kind", "quantity", "external": True}}. Read from
        today's open SELL stop orders and the active GTT / OCO smart orders. Cached for 15 s.
        """
        hit = self.__dict__.get("_ext_stops")
        if hit and time.time() - hit[0] < 15:
            return hit[1]
        out, raw = {}, {}
        fno = self._const("SEGMENT_FNO", "FNO")
        live = {"OPEN", "PENDING", "TRIGGER_PENDING", "ACKED", "NEW", "MODIFICATION_REQUESTED", "APPROVED"}

        def num(v):
            try:
                return float(v)
            except (TypeError, ValueError):
                return None
        try:
            r = self._call("get_order_list", segment=fno, page=0, page_size=100) or {}
            orders = r.get("order_list") if isinstance(r, dict) else r
            raw["orders"] = [o for o in orders or [] if str(o.get("order_type") or "").upper().startswith("SL")]
            for o in raw["orders"]:
                status = str(o.get("order_status") or "").upper()
                if str(o.get("transaction_type") or "").upper() != "SELL" or status not in live:
                    continue
                trig = num(o.get("trigger_price"))
                if trig:
                    out[str(o.get("trading_symbol"))] = {
                        "stop": trig, "kind": str(o.get("order_type")).upper(), "external": True,
                        "quantity": o.get("quantity"), "id": o.get("groww_order_id")}
        except Exception:
            pass
        for kind in ("GTT", "OCO"):
            try:
                r = self._call("get_smart_order_list", segment=fno,
                               smart_order_type=self._const(f"SMART_ORDER_TYPE_{kind}", kind),
                               status="ACTIVE", page=0, page_size=50) or {}
                orders = r.get("orders") if isinstance(r, dict) else r
                raw[kind] = orders or []
                for o in orders or []:
                    sym = str(o.get("trading_symbol") or "")
                    if not sym or sym in out:
                        continue
                    if kind == "OCO":
                        trig = num((o.get("stop_loss") or {}).get("trigger_price"))
                    else:
                        leg = o.get("order") or {}
                        if str(leg.get("transaction_type") or "").upper() != "SELL":
                            continue
                        if str(o.get("trigger_direction") or "DOWN").upper() not in ("DOWN", "BELOW", "LESS_THAN"):
                            continue
                        trig = num(o.get("trigger_price"))
                    if trig:
                        out[sym] = {"stop": trig, "kind": kind, "external": True, "quantity": o.get("quantity"),
                                    "id": o.get("smart_order_id")}
            except Exception:
                pass
        _save_raw("stops_raw.json", raw)        # to check against the Groww app if one is missed
        self._ext_stops = (time.time(), out)
        return out

    def protection_status(self, prot):
        """Groww's status for a protection order ('ACTIVE', 'OPEN', 'TRIGGERED', 'COMPLETED', ...) or None."""
        try:
            if prot["kind"] == "OCO":
                r = self._call("get_smart_order", segment=self._const("SEGMENT_FNO", "FNO"),
                               smart_order_type=self._const("SMART_ORDER_TYPE_OCO", "OCO"),
                               smart_order_id=prot["id"]) or {}
                return r.get("status")
            r = self._call("get_order_status", groww_order_id=prot["id"],
                           segment=self._const("SEGMENT_FNO", "FNO")) or {}
            return r.get("order_status")
        except Exception:
            return None

    def get_order_status(self, groww_order_id):
        return self._call(
            "get_order_status",
            groww_order_id=groww_order_id,
            segment=self._const("SEGMENT_FNO", "FNO"),
        ) or {}

    def get_option_chain(self, symbol_key, expiry=None):
        sym = config.SYMBOLS[symbol_key]

        if expiry is None:
            expiry = self.get_nearest_expiry(symbol_key)

        raw = self._call(
            "get_option_chain",
            exchange=self._const("EXCHANGE_NSE", "NSE"),
            underlying=sym["trading_symbol"],
            expiry_date=expiry.isoformat(),
        )

        return normalise_option_chain(raw or {}, expiry, source="groww")


def _session_only(df: pd.DataFrame) -> pd.DataFrame:
    """
    Keep candles that start inside the trading session (09:15 to 15:30 IST).

    After the close Groww can return an extra candle (e.g. stamped 15:35)
    carrying the index's closing-price calculation. It isn't traded price
    movement, and its jump distorts RSI, MACD and the levels, so drop it.
    """

    if df.empty:
        return df

    open_h, open_m = _hhmm(config.MARKET_OPEN)
    close_h, close_m = _hhmm(config.MARKET_CLOSE)

    stamps = pd.to_datetime(df["timestamp"])
    minutes = stamps.dt.hour * 60 + stamps.dt.minute
    in_session = (minutes >= open_h * 60 + open_m) & (minutes < close_h * 60 + close_m)

    return df[in_session].reset_index(drop=True)


def _groww_candles_to_df(rows) -> pd.DataFrame:
    """
    Groww candles: [timestamp, open, high, low, close, volume, open_interest]
    timestamp is "yyyy-MM-ddTHH:mm:ss" (IST) or epoch seconds.
    """

    if not rows:
        return pd.DataFrame(columns=CANDLE_COLUMNS)

    records = []
    for row in rows:
        row = list(row) + [None] * (7 - len(row))
        records.append(row[:7])

    df = pd.DataFrame(records, columns=CANDLE_COLUMNS + ["open_interest"])

    stamps = df["timestamp"]
    if pd.api.types.is_numeric_dtype(stamps):
        unit = "ms" if stamps.max() > 1e12 else "s"
        parsed = pd.to_datetime(stamps, unit=unit, utc=True).dt.tz_convert(IST).dt.tz_localize(None)
    else:
        parsed = pd.to_datetime(stamps)
        if parsed.dt.tz is not None:
            parsed = parsed.dt.tz_convert(IST).dt.tz_localize(None)

    df["timestamp"] = parsed
    df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0)

    return df


# ============================================================
# PROVIDER FACTORY
# ============================================================

def get_provider(mode=None, lookback_days=None):
    mode = (mode or config.DATA_MODE).lower()

    if mode == "groww":
        return GrowwDataProvider(lookback_days=lookback_days)

    if mode != "dummy":
        raise ValueError(f"Unknown DATA_MODE '{mode}'. Use 'dummy' or 'groww'.")

    return DummyDataProvider(lookback_days=lookback_days)
