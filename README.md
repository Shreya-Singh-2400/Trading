# NIFTY / BANKNIFTY Options Signal Assistant

Analyses NIFTY and BANKNIFTY trend across 1h, 15m and 5m candles and suggests
**BUY CALL**, **BUY PUT** or **NO TRADE**, with a suggested strike, approximate
premium levels and stop/target on the underlying.

Every decision is rule-based and traceable. An LLM is used only to explain the
result in plain English; it never decides the signal.

> **Not financial advice.** This is a decision-support tool. The rules are starting
> points, not a proven strategy. Option buyers can lose the entire premium. Backtest
> on real data and paper-trade before risking money.

## How a suggestion is made

1. **Per timeframe** (`trend_analyzer.py`): EMA 9/21/50 alignment, swing structure,
   MACD, RSI, price vs session VWAP, ADX/DI, Bollinger position → a bias.
2. **Across timeframes** (`multi_timeframe_analyzer.py`): 1h = direction (45%),
   15m = confirmation (35%), 5m = timing (20%) → overall bias, agreement, market state.
3. **Options advisor** (`options_advisor.py`):
   - Direction comes only from the overall bias (bullish → CALL, bearish → PUT).
   - **Blocks** the trade if lower timeframes don't confirm the 1h, timeframes or
     structures conflict, the trend is weak (low ADX, premium decay risk), the 5m RSI
     is stretched (no chasing), or it's before 09:30 / after 14:45 IST.
   - **Confidence points** from market state, full confirmation, momentum, structure,
     trend strength, and the option chain (PCR, heavy OI just ahead of price).
     Fewer than 3 points → NO TRADE. The option chain can lower confidence but never
     flips direction.
   - **Contract**: nearest expiry, the traded strike whose |delta| is closest to 0.55.
   - **Levels**: underlying stop = 1× 15m ATR, target = 2× 15m ATR; premium levels are
     delta-based estimates.

All thresholds live in `config.py`.

## Project structure

```
├── env.example                 # copy to .env and fill in
├── requirements.txt
├── config.py                   # symbols, thresholds, data and backtest settings
├── data_provider.py            # GrowwDataProvider (real) + DummyDataProvider (synthetic)
├── indicators.py               # EMA, RSI, MACD, ATR, ADX, Bollinger, session VWAP
├── trend_analyzer.py           # single-timeframe analysis
├── multi_timeframe_analyzer.py # 1h / 15m / 5m combination
├── options_advisor.py          # CALL / PUT / NO-TRADE + strike + levels (also a CLI)
├── engine.py                   # shared pipeline used by app, CLI and backtester
├── backtester.py               # walk-forward directional backtest
├── app.py                      # Streamlit dashboard
├── main_flow.py                # CrewAI terminal flow with LLM explanation (optional)
└── strategy.py                 # legacy single-timeframe rules (no longer used)
```

## Setup

```bash
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp env.example .env               # then edit .env
```

Note: the template is `env.example` (not `.env.example`) because `.gitignore` ignores
`.env.*`.

Start with `DATA_MODE=dummy` to check everything runs without a broker.

### Connecting Groww (real data)

You need an active **Groww Trading API subscription** for market data.
In `.env`, set `DATA_MODE=groww` and **one** of these:

| Method | Variables | Notes |
| --- | --- | --- |
| TOTP (recommended) | `GROWW_TOTP_KEY`, `GROWW_TOTP_SECRET` | No daily approval; a fresh token is generated on every start |
| API key + secret | `GROWW_API_KEY`, `GROWW_API_SECRET` | Requires daily approval in Groww |
| Access token | `GROWW_ACCESS_TOKEN` | Expires daily around 6 AM IST |

Keep keys only in your local `.env`. It is git-ignored; never commit it or share it.

The provider fetches 1h / 15m / 5m index candles (chunked to respect Groww's per-request
limits), the nearest expiry, and the option chain with greeks. If the token expires
mid-session it logs in again automatically. Index candles have no volume, so VWAP falls
back to a session time-weighted average; the dashboard labels this.

Groww's API docs: https://groww.in/trade-api/docs/python-sdk

## Run

```bash
python options_advisor.py     # quick terminal suggestion for both indices
streamlit run app.py          # dashboard
python backtester.py          # backtest, writes CSVs the dashboard reads
python main_flow.py           # CrewAI flow with LLM explanation (needs OPENAI_API_KEY)
```

### Open the dashboard on your phone

1. Keep the laptop on, connected to the same Wi-Fi as the phone, and run `streamlit run app.py`.
2. The terminal prints a **Network URL** such as `http://192.168.1.5:8501`. Open that on the phone.
3. If Windows Firewall asks, allow Python on **Private networks** only.

This only works on the same Wi-Fi, and only while the laptop is running it.

### Use it away from home (laptop stays at home)

Use [Tailscale](https://tailscale.com), a free private network between your own devices. The
dashboard is reachable only from devices signed in to your Tailscale account, never from the
public internet.

1. Set a password: add `APP_PASSWORD=<something strong>` to `.env`.
2. Install Tailscale on the laptop and the phone and sign in with the **same** account on both.
3. On the laptop, start the dashboard (`start_dashboard.bat`, or `streamlit run app.py`), then in a
   terminal run once:
   ```
   tailscale serve --bg 8501
   ```
   It prints an address like `https://your-laptop.your-tailnet.ts.net`. If Tailscale asks to
   enable HTTPS certificates, follow the link it shows.
4. On the phone, with Tailscale switched on, open that address (mobile data is fine), enter the
   password and add it to the home screen. Over https, the phone can also show notifications.

Keep the laptop plugged in and awake: Windows Settings → System → Power → "When plugged in, put my
device to sleep after" → **Never** (the screen can still turn off), and set closing the lid to
**Do nothing** if you close it. To start the dashboard automatically when you log in, press
`Win + R`, type `shell:startup` and put a shortcut to `start_dashboard.bat` in that folder.

### Expiry-day contracts

When the nearest expiry is today or tomorrow (`NEAR_EXPIRY_DAYS` in `config.py`), the
suggestion shows two contracts: the nearest expiry, labelled high risk, and the same trade on
the next expiry, which loses value to time decay much more slowly.

### Trade assistant (chat)

The dashboard has an "Ask the assistant" chat. It sees the rules' latest analysis (signal,
reasons, contracts, levels, option chain) and answers questions like "nearest or next expiry?".
It explains and compares; it doesn't make the call. It needs one of these in `.env`:

- `ANTHROPIC_API_KEY` for Claude (from console.anthropic.com; usage-billed, separate from a
  Claude.ai subscription), or
- `OPENAI_API_KEY` for OpenAI (from platform.openai.com).

### Groww shortcuts

The dashboard sidebar has buttons for the Groww **API keys** page and the **plan /
subscription** page. With TOTP login a new access token is created on every start, so you only
need them if the plan lapses or you replace your key.

## Loss alerts, balance and buying

- **Loss alert:** with auto-refresh on, the dashboard beeps and notifies when an open
  position is down ₹1,000, then again at ₹2,000, ₹3,000 and so on. Change the step with
  `LOSS_ALERT_RUPEES` in `.env`.
- **What it costs:** under a Buy call / Buy put signal you see your F&O balance (Groww's
  "option buy" balance), the suggested contract's cost for one lot, how many lots you can
  afford, or how much to add. If it doesn't fit, the nearest cheaper strike that does is
  shown too (never below delta 0.20).
- **Buying:** off by default. Add `ALLOW_ORDERS=1` (and `APP_PASSWORD`) to `.env` to show Buy
  buttons. Buy → shows a confirm box with a fresh LIMIT price, lots, cost and balance after →
  **Confirm buy** places one order. Intraday (MIS) for scalp / 30-min, NRML for BTST. Max
  `ORDER_MAX_LOTS` lots per order.
- **Exiting:** with orders on, each bought position gets an **Exit** button → confirm box
  (quantity, fresh limit price at the bid, P&L) → **Confirm exit** sends one SELL LIMIT with the
  same product (MIS/NRML) as the position.
- **Budget picks:** for each expiry it also shows the strongest contract costing up to
  `NIFTY_BUDGET` (₹5,000) / `BANKNIFTY_BUDGET` (₹10,000) per lot.
- **Assistant:** the green **Ask AI** button, bottom-right, opens the chat.

## Backtesting

`backtester.py` walks forward through 5m candles. At each candle close it runs the full
analysis using only candles that had closed by then, enters at the next candle's open,
and exits on stop, target, an opposite signal, or 15:15 square-off (real data).

It trades the **index itself** (CALL = long, PUT = short), so it tests whether the
direction calls are right. It does not simulate option premiums, which also lose value to
theta and IV changes, so a profitable directional backtest is necessary but not
sufficient. Set `BACKTEST_DAYS` in `config.py` (Groww allows 30 days per 5m request; the
provider chunks longer ranges).

On synthetic data (a random walk) the backtest should lose roughly the trading costs.
That is the expected result and a useful check that there is no look-ahead bias.

## Next steps

- Backtest on several months of real Groww data and tune `config.py` thresholds.
- Simulate actual option P&L using Groww's historical FNO candles (`get_contracts` +
  `get_historical_candles` with `SEGMENT_FNO`).
- Paper-trade the suggestions for a few weeks before considering real orders.

## News & events

The orange **News** button (bottom-left; the AI chat is bottom-right) and a "Next big event" line under the forecast use:
- **Forex Factory's** weekly calendar feed: high/medium impact US, China, Europe, Japan, UK events
  in IST with forecast / previous / actual. Fetched at most once an hour.
- **NSE (nseindia.com)**: trading holidays and the latest announcements from each index's
  heavyweight stocks. Fetched at most every 30 minutes. NSE sometimes blocks scripted
  requests; the rest of the dashboard keeps working when it does.

- **Headlines** from Economic Times, Moneycontrol and a Google News search (US Fed, RBI, tariffs,
  Trump, crude oil...), fetched at most every 15 minutes; the ones most likely to move Indian indices
  are listed first. **Summarise the news (AI)** turns them and the key events into a short "what
  matters and why" list (shared by phone and laptop for the hour).
- The calendar shows only **key events** (high impact, US / China / central-bank decisions) unless
  you switch on **Show all calendar events**.

Effect on signals (fixed rules): scalp and 30-min reads **sit out from 15 min before to 10 min
after a high-impact event**; BTST warns about high-impact events overnight and holidays before the
next session. Headlines don't change the call; the **AI news brief** button and the chat explain them.


## Price-action rules (yesterday's levels, premiums, triangles, straddle)

Added on top of the indicator reads for scalp and up-to-30-min trades:
- **Yesterday's high / low / open / close**: a 5-min close beyond yesterday's high (calls) or low
  (puts) earns a point; yesterday's level just ahead is flagged as a likely ceiling / floor; trading
  against a broken level is blocked.
- **ATM CALL and PUT premium charts (1-min)**: a call needs the CALL premium rising and the PUT
  falling over the last 5 minutes (and the reverse for puts). Both rising = volatility, not
  direction: blocks scalps, warns on 30-min trades. Shown as two small charts under the day trend.
- **Stops** at the previous 5-min candle's low/high or the nearest support/resistance (with a
  minimum and maximum distance), falling back to the ATR stop.
- **Triangles** on the 5-min chart: a breakout close in the trade's direction earns a point, a
  breakout against it blocks, and being inside a triangle is a "wait for the breakout" warning.
- **Expiry day**: a straddle (jodi) card with the cost of the ATM CALL + PUT, break-even levels, a
  cheaper strangle, and how much range a typical day has left.
- **Signal log** (`signal_log.csv`, not in git): every Buy call / Buy put on live data is scored as
  TARGET, STOP or TIMEOUT, with win rate and average points per read.

## Booking profit on open positions

The **index stop only ever trails in your favour**: as the index moves your way, the stop moves
up to the nearest level behind it (down, for puts), and it never moves back even if price returns.

For each bought option the dashboard remembers the best premium since you bought it
(`.position_peaks.json`). Once you've been up 15%+, a **trailing exit** keeps part of the best
profit (50% of it for a 15–40% best gain, 65% for 40–80%, 75% above that); if the premium falls
there the card turns **Book profit** and you get the sound / notification. While you're 10%+ up it
also watches for **pullback signs**: a 5-min close back through the previous candle, premiums
flipping, the index at its target level, a stretched 5-min RSI, the index back through VWAP, and
after 15:00 for intraday. One sign = **Tighten**; two or more = **Book profit**. These are signs,
not certainties.

**How much to sell** is worked out from the odds over the next 30 minutes, per lot: the premium
you'd gain if the index reaches the next level in your favour (U), what you'd give back if it falls
to your trailing stop / trailing exit (D), and 30 minutes of time decay (T). The chance p starts at
the hit rate of your last 30+ signals in the signal log (50% until then) and moves with the reads,
premiums and pullback signs. Expected value of holding = p·U − (1−p)·D − T; the Kelly share
f = EV / U says how much of the position the edge justifies (all of it at 0.40+). The rest is sold,
in whole lots. EV below zero means sell all. Floors that always apply: stop hit → all; intraday
after 15:00 → all; trailing exit hit → 75%+ (all if the day trend isn't with you); target reached
→ 50%+. The card shows the numbers, the alert says how many lots, and the Exit box is pre-filled.

## Scalper view

Under the day trend: three 1-minute candle charts side by side (stacked on phones), like a
broker's scalper screen: the at-the-money **CALL premium**, the **index (spot)**, and the **PUT
premium**. Each has EMA 9 (blue), volume (options) and RSI 14 (gold). The spot chart also shows
yesterday's high / low, yesterday's close and triangle lines when there is one. Below them, one
line says whether the premiums confirm a side over the last 5 minutes.

## Forecast model (what's likely next)

`forecast.py` trains on about 6 months of Groww 5-minute candles (plus daily candles) for each
index and predicts, for the latest candle: the chance the index is higher in 15 and 30 minutes, the
likely 30-minute move (20th / 50th / 80th percentile), and the chance of a pullback in the next 10
minutes. Inputs combine everything the app looks at: EMAs, RSI, MACD, ADX, Bollinger, VWAP, momentum,
volatility, yesterday's high / low / open / close, the first 5-minute candle's high / low / middle,
the gap, range used, time of day and weekday.

- **Tested honestly:** walk-forward on the newest ~10 weeks (each block predicted by models trained
  only on earlier days), with a day-level bootstrap. The "Forecast model: how it was tested" section
  shows accuracy and AUC. If it doesn't beat a coin flip reliably, it says "no proven edge" and the
  Forecast tab won't suggest trades.
- **Trades:** the Forecast tab (default) buys a call / put only when the chance is above the
  threshold that was right 56%+ of the time on unseen days.
- **Exits:** with an edge, the model's 30-minute odds and pullback chance drive the profit-booking
  maths and pullback warnings.
- **Live track record:** every forecast is logged (`forecast_log.csv`) and scored 15 / 30 minutes
  later; the card shows the live hit rate.
- **Training:** starts automatically in the background when the dashboard runs and the model is
  missing or older than the last close (takes a few minutes the first time). Or run
  `python forecast.py`. Needs `pip install -r requirements.txt` (scikit-learn).
