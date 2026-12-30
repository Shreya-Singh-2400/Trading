"""
Central place for symbols, data settings and analysis thresholds.

Treat every number here as a starting point to tune with backtesting,
not as "the strategy".
"""

import os

from dotenv import load_dotenv

load_dotenv()


# ============================================================
# DATA SOURCE
# ============================================================

# "groww" (real data, the default) or "dummy" (synthetic data, for testing the code only)
DATA_MODE = os.getenv("DATA_MODE", "groww").strip().lower()

SYMBOLS = {
    "NIFTY": {
        "exchange": "NSE",
        "segment": "CASH",
        "trading_symbol": "NIFTY",
        "groww_symbol": "NSE-NIFTY",
        "strike_step": 50,
        "lot_size": 65,   # NSE revision, contracts from Jan 2026
    },
    "BANKNIFTY": {
        "exchange": "NSE",
        "segment": "CASH",
        "trading_symbol": "BANKNIFTY",
        "groww_symbol": "NSE-BANKNIFTY",
        "strike_step": 100,
        "lot_size": 30,   # NSE revision, contracts from Jan 2026
    },
}

# Timeframes analysed (label -> minutes). Higher timeframes carry more weight
# in multi_timeframe_analyzer.py.
TIMEFRAMES = {
    "1h": 60,
    "15m": 15,
    "5m": 5,
}

# Candles kept per timeframe after indicators are computed
# (indicators are computed on the full fetched history first).
CANDLE_LIMITS = {
    1: 800,
    1440: 300,
    60: 200,
    15: 300,
    5: 375,
}

# Minimum completed candles per timeframe before analysis is trusted.
MIN_CANDLES_FOR_ANALYSIS = 60

# Calendar days of history fetched from Groww for live analysis.
# 5m:  10 days  ~ 7 sessions x 75 candles
# 15m: 30 days  ~ 21 sessions x 25 candles
# 1h:  90 days  ~ 62 sessions x 7 candles
GROWW_LOOKBACK_DAYS = {
    1: 4,     # 1-minute candles: live price line, scalps and opening mode
    1440: 400,  # daily candles: about a year, for the long-term view
    5: 10,
    15: 30,
    60: 90,
}

# Groww's maximum span per historical-candles request (from their docs).
# Extra series the forecast model reads (not traded, not shown as an index tab)
AUX_SYMBOLS = {
    "INDIAVIX": {"exchange": "NSE", "segment": "CASH", "trading_symbol": "INDIAVIX", "groww_symbol": "NSE-INDIAVIX"},
}

GROWW_MAX_DAYS_PER_REQUEST = {
    1: 30, 2: 30, 3: 30, 5: 30,
    10: 90, 15: 90, 30: 90,
    60: 180, 240: 180, 1440: 180,
}

# NSE cash session (IST)
MARKET_OPEN = "09:15"
MARKET_CLOSE = "15:30"
# F&O trades until 15:45 since 7 Dec 2026 (index contracts expiring that day: 15:30); the cash market's
# continuous session still ends 15:30 (closing auction to 15:40), so candles and the index use MARKET_CLOSE
FNO_CLOSE = os.getenv("FNO_CLOSE", "15:45")

# Legacy settings used by main_flow / data_provider.get_candles default
CANDLE_INTERVAL_MINUTES = 5


# ============================================================
# INDICATORS
# ============================================================

EMA_FAST = 9
EMA_SLOW = 21
RSI_PERIOD = 14
RSI_OVERBOUGHT = 70
RSI_OVERSOLD = 30
VWAP_DEVIATION_PCT_THRESHOLD = 0.3


# ============================================================
# CALL / PUT ADVISOR
# ============================================================

# Don't chase: skip a CALL if 5m RSI is above this (PUT if below the mirror).
RSI_CHASE_LIMIT_LONG = 72
RSI_CHASE_LIMIT_SHORT = 28

# Time-of-day gates (only applied to real-clock data, i.e. Groww mode)
NO_TRADE_BEFORE = "09:30"       # skip the opening auction volatility
NO_NEW_TRADES_AFTER = "14:45"   # little time left for an intraday option buy

# Opening mode (opening_advisor.py): before this time the dashboard uses an
# opening-range breakout on 1-minute candles instead of the regular rules.
OPENING_MODE_UNTIL = "09:30"
OPENING_RANGE_MINUTES = 5       # 09:15-09:20 sets the opening range
OPENING_CONFIRM_CANDLES = 2     # 1-minute closes beyond the range to confirm a breakout
OPENING_TARGET_R = 2.0          # target = this many times the risk to the stop
OPENING_BIG_GAP_PCT = 0.6       # warn when the open gaps more than this % from yesterday

# Scalp (short_term.py): 1-minute momentum bursts, ~1-10 minute holds
SCALP_START = "09:20"
SCALP_STOP = "15:10"
SCALP_BREAKOUT_LOOKBACK = 3     # trigger: close beyond the last N one-minute candles
SCALP_MIN_ADX = 20
SCALP_RSI_STRETCH = 78          # 1-minute RSI beyond this (or below 100-this) = exhausted
SCALP_TARGET_R = 1.5            # target = this many times the risk
SCALP_MAX_HOLD_MIN = 10

# Up to 30 minutes (short_term.py): 5m/15m trend, 1h as a filter
SWING_START = "09:30"
SWING_STOP = "14:50"
SWING_MIN_ADX = 18
SWING_STOP_ATR = 1.2            # stop = this x 5-minute ATR
SWING_TARGET_ATR = 2.0          # target = this x 5-minute ATR
SWING_MAX_HOLD_MIN = 30

# BTST (btst.py): overnight option buy, exit after the next open
BTST_START = "15:20"          # a firm BTST call only from here; before it the card says "building"
BTST_STOP = "15:40"           # F&O trades to 15:45 (the index itself stops at 15:30)
BTST_LOC_THRESHOLD = 0.7      # closing in the top / bottom 30% of today's range
BTST_MIN_AGREEMENT = 3        # net signals (of 5) pointing the same way
BTST_MIN_HIT_RATE = 50        # % of similar past days that gapped the right way
BTST_MIN_POINTS = 4
BTST_MIN_REWARD_RISK = 1.0    # expected gap must be at least the distance to the stop
BTST_SWING_MIN = 45           # stop beyond the swing high / low of the last 45 minutes

# Your open positions (positions.py)
POSITION_PREMIUM_STOP_PCT = 30   # suggested exit if the premium falls this % below your buy price
SHOW_POSITIONS = os.getenv("SHOW_POSITIONS", "1").strip() != "0"
DEMO_POSITIONS = os.getenv("DEMO_POSITIONS", "").strip() == "1"   # dummy mode previews only

# Alert when an open position's loss crosses this many rupees (and every further step of it)
LOSS_ALERT_RUPEES = float(os.getenv("LOSS_ALERT_RUPEES", "1000") or 1000)

# ---------- Buying from the dashboard ----------
# Off unless ALLOW_ORDERS=1 in .env (and APP_PASSWORD must be set too).
# Orders are always: BUY, LIMIT price, the lots you pick (max ORDER_MAX_LOTS),
# placed only after you press Confirm. Nothing is ever bought automatically.
ALLOW_ORDERS = os.getenv("ALLOW_ORDERS", "").strip() == "1"
ORDER_MAX_LOTS = int(os.getenv("ORDER_MAX_LOTS", "2") or 2)
# Per-lot spend you're comfortable with; the dashboard also shows the best contract
# whose one lot costs up to this, for each expiry (nearest and next)
TRADE_BUDGET = {
    "NIFTY": float(os.getenv("NIFTY_BUDGET", "5000") or 5000),
    "BANKNIFTY": float(os.getenv("BANKNIFTY_BUDGET", "10000") or 10000),
}
STOCK_BUDGET = float(os.getenv("STOCK_BUDGET", "5000") or 5000)   # per-lot spend for stock options
DAILY_LOSS_LIMIT = float(os.getenv("DAILY_LOSS_LIMIT", "5000") or 5000)   # "Stop for today" once the day's F&O P&L is this far down
BROKERAGE_PER_ORDER = float(os.getenv("BROKERAGE_PER_ORDER", "20") or 20)   # Groww F&O: Rs 20 per order
LIMIT_BUFFER_PCT = 1.0        # limit price this % above the last price when no ask is quoted
CHEAPEST_DELTA = 0.20         # cheaper strikes below this |delta| are shown only as a marked "long shot"
LONG_SHOT_DELTA = 0.05        # ...and never below this
DEMO_BALANCE = float(os.getenv("DEMO_BALANCE", "0") or 0)   # dummy mode previews only

# Dashboard auto-refresh interval (seconds)
AUTO_REFRESH_SECONDS = int(os.getenv("AUTO_REFRESH_SECONDS", "60"))
# Open positions get a quick price check this often (seconds), separate from the full analysis above.
# Groww allows 10 live-price calls a second / 300 a minute; one check = 1-2 calls.
FAST_REFRESH_SECONDS = max(2, int(os.getenv("FAST_REFRESH_SECONDS", "3")))

# Minimum confidence points for a trade (see options_advisor.py)
MIN_CONFIDENCE_POINTS = 3

# Option strike selection: pick the liquid strike whose |delta| is closest to this
TARGET_DELTA = 0.55

# If the nearest expiry is this many days away or fewer (0 = expires today,
# 1 = tomorrow), also suggest the same trade on the NEXT expiry, which loses
# value to time decay much more slowly.
NEAR_EXPIRY_DAYS = 1

# Groww pages linked from the dashboard sidebar
GROWW_LINKS = {
    "API keys (regenerate TOTP)": "https://groww.in/trade-api/api-keys",
    "Plan / subscription": "https://groww.in/trade-api/strategies",
    "API docs": "https://groww.in/trade-api/docs/python-sdk",
}

# Underlying stop / target as multiples of the 15m ATR
STOP_ATR_MULT = 1.0
TARGET_ATR_MULT = 2.0

# Option-chain filters (used as confirmation only, never to flip direction)
PCR_SUPPORTS_CALL = 1.0     # put/call OI ratio at or above -> supports a CALL
PCR_SUPPORTS_PUT = 0.75     # at or below -> supports a PUT
OI_WALL_PROXIMITY_PCT = 0.3 # heavy opposing OI within this % of spot -> caution
OI_WALL_STRIKE_WINDOW = 10  # strikes either side of ATM considered for OI walls


# ============================================================
# BACKTEST
# ============================================================

BACKTEST_DAYS = 5               # days of 5m candles to walk through
INITIAL_CAPITAL = 100000.0
POSITION_SIZE = 1               # units of the index (P&L in index points)
SLIPPAGE_PCT = 0.0002           # placeholder, not broker-specific
TRANSACTION_COST_PCT = 0.0003   # placeholder, not broker-specific
INTRADAY_SQUAREOFF = "15:15"    # applied to real (Groww) data only


# ============================================================
# LLM (explanation layer only)
# ============================================================

LLM_MODEL = os.getenv("OPENAI_MODEL", "gpt-5.6-luna")

# Claude is used instead of OpenAI when ANTHROPIC_API_KEY is set
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5")  # fast; set claude-sonnet-5-5 for deeper answers
ASK_MODEL = os.getenv("ASK_MODEL", "claude-sonnet-5-5")   # "Ask Claude" on Commodities / Stocks cards: deeper answers
OPENING_MODE_FORCE = os.getenv("OPENING_MODE_FORCE", "").strip() == "1"  # for testing only
