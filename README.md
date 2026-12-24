# Trading Agent: NIFTY / BANKNIFTY options dashboard

A personal dashboard for **NIFTY and BANKNIFTY options (F&O)** that runs on your own laptop,
reads live data from your **Groww Trading API** account, and works on your phone (also away
from home).

It does four jobs:

1. **Predicts** what's likely next: a machine-learning forecast (chance of the index being higher
   in 15 / 30 minutes, the likely move, the chance of a pullback), tested on days it never saw.
2. **Suggests trades**: Buy call / Buy put / No new trade, with the contract, stop-loss, target, cost
   per lot against your balance, and cheaper choices that fit your budget.
3. **Manages open trades**: trailing stop-loss, trailing exit, pullback warnings, how many lots
   to book, and loss / profit alerts with sound and notifications.
4. **Explains**: an AI chat assistant, an AI news summary, and the full reasoning behind every call.

> **Not financial advice.** This is a decision-support tool built for one person's own use.
> Forecasts are probabilities, not certainties; the model says plainly when it has no proven
> edge. Option buyers can lose the whole premium. Use small size until the signal log and the
> model's live record show an edge.

---

## Contents

- [Features](#features)
- [Tech stack](#tech-stack)
- [Architecture](#architecture)
- [Pipelines](#pipelines)
- [Project structure](#project-structure)
- [Setup](#setup)
- [Running it](#running-it)
- [Phone and remote access](#phone-and-remote-access)
- [Using the dashboard](#using-the-dashboard)
- [Settings (.env)](#settings-env)
- [Files the app writes](#files-the-app-writes)
- [Troubleshooting](#troubleshooting)

---

## Features

| Area | What you get |
| --- | --- |
| **Forecast** | ML model per index: P(up in 15 min), P(up in 30 min), 30-min move range (20 / 50 / 80th percentile), P(dip / pop within 10 min). Walk-forward tested; trades only above a tested confidence threshold; retrains daily; live track record. |
| **Trade reads** | Four tabs: **Forecast** (model-driven, default), **Scalp** (1–10 min, 1-min chart), **Up to 30 min** (5 / 15-min trends), **BTST** (overnight, gap history). Opening mode 09:15–09:30. |
| **Rules used** | EMA 9 / 21 / 50, RSI, MACD, ADX / DI, Bollinger, VWAP, yesterday's high / low / open / close, first 5-minute candle high / low / middle, CALL vs PUT premium confirmation, 5-min triangles, gap-fade / reversal days, option chain (PCR, OI walls), news / economic-event no-trade window. |
| **Contracts and money** | Strike near delta 0.55, nearest vs next expiry (expiry-day warning), F&O balance, cost per lot, "within ₹5,000 / ₹10,000" picks per expiry, a pick that fits your balance, expiry-day straddle (jodi) break-evens. |
| **Orders (opt-in)** | Buy and Exit buttons with a confirm step, LIMIT orders, lot caps, stale-price and bad-quote checks. Off unless `ALLOW_ORDERS=1`. Nothing is ever bought or sold automatically. |
| **Stop-loss at Groww (opt-in)** | "Place stop-loss at ₹X" on each bought position puts the order at Groww (OCO stop + target for NRML, SL-M for MIS), so it fires even if the laptop is off. With *Keep it trailing* on, the dashboard moves that stop up (never down) as the trailing stop rises, and cancels it when the position is closed or before an Exit. |
| **Live position check** | Open positions get a fresh price every few seconds (`FAST_REFRESH_SECONDS`) while the market is open: P&L, trailing exit and stop hits update and alert within seconds; the full analysis still runs every minute. |
| **Open positions** | Reads your Groww F&O positions: stop-loss that only trails in your favour, trailing exit on the premium, pullback signs, expected-value + Kelly sizing for partial exits ("sell 2 of 4 lots"), loss alerts every ₹1,000. |
| **Charts** | Scalper view: ATM CALL premium, index spot and ATM PUT premium as 1-min candles with EMA 9, volume and RSI 14; key levels drawn on the spot chart; enlarge on hover. |
| **News** | Forex Factory economic calendar (key events only), NSE holidays and heavyweight announcements, market headlines (Economic Times, Moneycontrol, Google News), AI news summary. |
| **Assistant** | Floating **Ask AI** chat (Claude, or OpenAI as fallback) that sees the live analysis, your positions and the news. |
| **Phone** | Home-screen app icon, password lock, Tailscale for access outside home, sound / vibration / notification alerts, laptop shutdown scheduling from the phone. |
| **Track record** | Signal log (every Buy signal scored TARGET / STOP / TIMEOUT) and forecast log (every forecast scored 15 / 30 min later). |

---

## Tech stack

| Layer | Technology |
| --- | --- |
| Language | Python 3.11 |
| Dashboard / UI | [Streamlit](https://streamlit.io) 1.5x (fragments for auto-refresh, popovers, segmented controls), custom CSS, hand-drawn SVG charts, Inter font (bundled) |
| Market data and orders | [Groww Trade API](https://groww.in/trade-api/docs/python-sdk) via `growwapi`; TOTP login with `pyotp` |
| Data and indicators | pandas, numpy (indicators written in-house: EMA, RSI, MACD, ATR, ADX / DI, Bollinger, session VWAP) |
| Machine learning | scikit-learn (regularised logistic regression, histogram gradient boosting, quantile regression), joblib for saving models |
| AI explanations | Anthropic Claude API (`anthropic`, default model `claude-haiku-5-5`, streamed), OpenAI (`openai`) as fallback |
| News | `requests` + RSS / JSON feeds (Forex Factory calendar, NSE, Economic Times, Moneycontrol, Google News) |
| Remote access | [Tailscale](https://tailscale.com) Serve (private HTTPS on your own devices only) |
| Windows integration | `shutdown` and Task Scheduler (`schtasks`) for laptop shutdown; `start_dashboard.bat` for auto-start |
| Optional | CrewAI + LiteLLM for the terminal flow (`main_flow.py`) |

---

## Architecture

Everything runs on **your laptop**. The phone is only a screen that reaches the laptop over
your home Wi-Fi or Tailscale.

```mermaid
flowchart LR
    subgraph Outside["Outside services"]
        G["Groww Trade API<br/>candles, option chain,<br/>quotes, positions, balance, orders"]
        N["News feeds<br/>Forex Factory, NSE,<br/>ET, Moneycontrol, Google News"]
        L["Claude / OpenAI API"]
    end

    subgraph Laptop["Your laptop (Python)"]
        DP["data_provider.py<br/>Groww login + fetching"]
        EN["engine.py<br/>one analysis per refresh"]
        subgraph Brains["Analysis"]
            IND["indicators.py<br/>trend_analyzer.py<br/>multi_timeframe_analyzer.py"]
            RULES["short_term.py, opening_advisor.py<br/>btst.py, lead_rules.py, longterm.py"]
            FC["forecast.py (ML)<br/>forecast_signal.py"]
            OPT["options_advisor.py<br/>budget.py"]
            POS["positions.py<br/>profit_guard.py"]
            NW["news.py"]
        end
        LOGS[("signal_log.csv<br/>forecast_log.csv<br/>models/")]
        UI["app.py + ui_theme.py<br/>Streamlit dashboard"]
        AL["alerts.py, llm.py<br/>laptop_power.py"]
    end

    P["Phone / browser"]

    G --> DP --> EN
    N --> NW
    EN --> IND & RULES & FC & OPT & POS & NW
    FC <--> LOGS
    EN --> LOGS
    EN --> UI
    UI --> AL
    AL --> L
    UI -- "Buy / Exit (after Confirm)" --> DP --> G
    UI <-- "Wi-Fi or Tailscale" --> P
```

### Layers

| Layer | Files | Responsibility |
| --- | --- | --- |
| **Data** | `data_provider.py`, `config.py` | Groww login (TOTP / key / token, auto re-login), chunked candle history, session filtering, option chain with greeks, expiries, quotes, previous close, positions, balance, option candles, LIMIT orders. A synthetic `DummyDataProvider` exists only for testing the code. |
| **Indicators and trends** | `indicators.py`, `trend_analyzer.py`, `multi_timeframe_analyzer.py` | Indicators, per-timeframe bias, and a 1h (45%) / 15m (35%) / 5m (20%) weighted day trend. |
| **Trade reads** | `forecast_signal.py`, `short_term.py`, `opening_advisor.py`, `btst.py`, `options_advisor.py`, `lead_rules.py`, `longterm.py` | Each read returns the same shape: action, direction, confidence points, reasons, blockers, warnings, levels, contract(s). |
| **Prediction** | `forecast.py` | Features, labels, walk-forward training and testing, live prediction, logging, background daily retraining. |
| **Money and positions** | `budget.py`, `positions.py`, `profit_guard.py` | Cost vs balance, cheaper picks, order prices; position verdicts, trailing stops / exits, EV + Kelly exit sizing. |
| **Context** | `news.py` | Events, holidays, announcements, headlines; the event no-trade rule. |
| **Orchestration** | `engine.py` | Runs everything for one index and returns one result dictionary the UI, chat and logs share. |
| **Presentation** | `app.py`, `ui_theme.py`, `static/` | Streamlit page, auto-refresh fragment, cards, charts, floating buttons, per-index theme. |
| **Side services** | `alerts.py`, `llm.py`, `signal_log.py`, `laptop_power.py` | Alert diffing, AI chat / brief, signal scoring, Windows shutdown control. |

---

## Pipelines

### 1. Live analysis (every refresh, default every 60 s)

```
Groww ──► candles 1m / 5m / 15m / 1h / daily, option chains (nearest + next expiry),
          quote (official prev close), positions, balance, ATM CALL / PUT 1-min candles
   │
   ▼
engine.run_live_analysis(symbol)
   1. Clean data: drop the post-close candle, keep only completed candles (no look-ahead)
   2. Indicators per timeframe ─► trend per timeframe ─► weighted day trend
   3. Context: today's stats, yesterday's OHLC, first 5-min candle, levels to watch,
      1-year view, triangles, premium confirmation, news / events
   4. Reads: Forecast (ML) · Scalp · Up to 30 min (or Opening mode) · BTST
   5. Event rule: sit out 15 min before to 10 min after a high-impact release
   6. Contracts: strike near delta 0.55, nearest / next expiry, premium stop / target
   7. Positions: stop-loss (trails only in your favour), trailing exit, pullback signs,
      EV / Kelly exit size
   8. Logs: record new Buy signals and forecasts; score earlier ones
   │
   ▼
one result dict ──► dashboard cards and charts
               ──► alerts (diff with the previous refresh: signal flips, stop / target,
                   loss steps, book-profit) ──► sound, vibration, notification
               ──► AI chat / explanation context
```

### 2. Forecast model (machine learning)

```
Training (automatic: first run, then daily after 15:35; or `python forecast.py` / retrain.bat)
   Groww: 5-min + daily candles since 2020, per index, plus the other index and India VIX,
          kept in history/ (first run downloads everything, later runs only the new days)
     ─► history choice: "last year only" vs "all years, older days fading (half-life 1 year)",
        both tested on the same unseen days; the better one is used
     ─► 32 features per candle (EMA gaps / slope, RSI, MACD, ADX, DI, Bollinger, VWAP,
        returns 5 min–3 h, volatility, yesterday's levels, first 5-min candle levels,
        gap, range used, time of day, weekday)
     ─► labels: up in 15 / 30 min, 30-min move, dip / pop ≥ ½ ATR within 10 min
     ─► walk-forward test: newest days (up to ~48 weeks) in 4 blocks, each predicted by models
        trained only on earlier days; pick logistic / trees / blend per question
     ─► day-level bootstrap of AUC; "edge" only if AUC ≥ 0.52, the unlucky-case AUC
        is > 0.50, and a confidence level exists that was right ≥ 56% on ≥ 10% of candles
     ─► final models refit on all days ─► models/<INDEX>.joblib + report.json

Live
   latest completed 5-min candle ─► same features ─► probabilities and range
     ─► Forecast card; its trade appears under the card only with a proven edge, above the threshold;
        it is also a second opinion on the Scalp / Up to 30 min reads ("model agrees" / "leans the other way")
     ─► profit_guard (odds for exits) ─► forecast_log.csv (scored after 15 / 30 min)
     ─► live correction: after ~2 weeks of scored forecasts, the percentages are scaled to how
        often the model was actually right over the last month (never made more confident)

Lead's setups (marubozu, second dip)
   each live firing ─► rules_log.csv ─► index move 15 min later ─► after 20 results in
   45 days, a setup that's been working shows as a stronger reason, a failing one as a caution
```

### 3. Orders (only with `ALLOW_ORDERS=1` and `APP_PASSWORD` set)

```
Buy / Exit button ─► fresh quote ─► LIMIT price (ask / bid, or last ± 1%)
   ─► checks: market open, price within 30% of the shown premium, cost ≤ balance,
      lots ≤ ORDER_MAX_LOTS, exit uses the position's own product (MIS / NRML)
   ─► confirm box (valid 60 s) ─► one Groww order ─► "Orders sent" in the bell panel
```

---

## Project structure

```
├── app.py                     # Streamlit dashboard (layout, auto-refresh, buttons, chat, news)
├── ui_theme.py                # CSS, cards, SVG candle charts, forecast card, themes
├── engine.py                  # one full analysis per index per refresh
├── config.py                  # symbols, lot sizes, thresholds, timings, env settings
├── data_provider.py           # Groww provider (real) + dummy provider (tests only)
├── indicators.py              # EMA, RSI, MACD, ATR, ADX/DI, Bollinger, VWAP
├── trend_analyzer.py          # trend on one timeframe
├── multi_timeframe_analyzer.py# weighted day trend
├── forecast.py                # ML forecast: features, training, testing, prediction, logs
├── forecast_signal.py         # turns the forecast into a trade read (shown under the forecast card)
├── short_term.py              # Scalp and Up-to-30-min reads
├── opening_advisor.py         # 09:15–09:30 opening-range read
├── btst.py                    # overnight (BTST) read
├── lead_rules.py              # yesterday's levels, premium confirmation, triangles, stops, straddle
├── longterm.py                # 1-year view (1M/3M/6M/1Y, 20/50/200-day averages)
├── options_advisor.py         # strike picking, expiry choice, premium levels (+ terminal CLI)
├── budget.py                  # cost vs balance, cheaper / budget picks, order prices
├── positions.py               # open positions: verdicts, stops, targets
├── profit_guard.py            # trailing stop / exit, pullback signs, EV + Kelly exit sizing
├── news.py                    # events, holidays, announcements, headlines, event rule
├── alerts.py                  # what changed since the last refresh → alert messages
├── llm.py                     # AI chat, explanation and news brief (Claude / OpenAI)
├── signal_log.py              # records and scores Buy signals
├── laptop_power.py            # shut the laptop down at a time / every weekday
├── backtester.py              # older rule backtest (CLI; not shown on the dashboard)
├── main_flow.py               # optional CrewAI terminal flow
├── strategy.py                # legacy rules (unused)
├── start_dashboard.bat        # double-click / auto-start on Windows
├── env.example                # template for .env
├── requirements.txt
├── .streamlit/config.toml     # dark theme, static files, minimal toolbar
└── static/                    # app icon, bundled Inter font
```

---

## Setup

**Requirements:** Windows (macOS / Linux work too, except laptop shutdown), Python 3.11, a
Groww account with an active **Trading API** subscription, and optionally an Anthropic or
OpenAI API key for the chat.

```powershell
git clone https://github.com/Shreya-Singh-2400/Trading.git
cd Trading
python -m venv .venv
.venv\Scripts\activate             # macOS / Linux: source .venv/bin/activate
pip install -r requirements.txt
copy env.example .env              # macOS / Linux: cp env.example .env
```

Then open `.env` and fill in at least the Groww login (see [Settings](#settings-env)).

### Groww login

On Groww's Trade API page create **one** TOTP key. In `.env`:

```
DATA_MODE=groww
GROWW_TOTP_KEY=<the long token that starts with eyJ...>
GROWW_TOTP_SECRET=<the base32 code shown under the QR code>
```

A fresh access token is made on every start, so no daily approval is needed. Keys stay only in
`.env`, which is git-ignored. Never commit it, paste it into a chat, or show it in a screenshot.

---

## Running it

| What | Command |
| --- | --- |
| Dashboard | `streamlit run app.py`, then open http://localhost:8501 |
| Dashboard, double-click | `start_dashboard.bat` (also fetches the latest merged code and packages first) |
| Start with Windows | `Win + R` → `shell:startup` → put a shortcut to `start_dashboard.bat` there |
| Train the forecast model now | `python forecast.py` (otherwise it trains itself in the background) |
| Retrain every weekday at 15:45, dashboard open or not | Once, in PowerShell in this folder: `$a = New-ScheduledTaskAction -Execute "$PWD\retrain.bat" -WorkingDirectory "$PWD"; $t = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 15:45; Register-ScheduledTask -TaskName "Trading retrain" -Action $a -Trigger $t` |
| Quick terminal suggestion | `python options_advisor.py` |
| After pulling new code | `Ctrl + C`, `git pull`, `pip install -r requirements.txt`, `streamlit run app.py` |

Run only **one** copy. If the address shows `localhost:8502`, an older copy is still holding
8501: close all Streamlit windows and start one.

The first start downloads candles since 2020 and trains the forecast model (up to ~10 minutes
per index the first time, then 2–4 minutes a day). The Forecast card says
"Training…" until then; everything else works meanwhile.

---

## Commodities and Stocks sections

The top tabs (like Groww's) switch between **Index F&O** (everything above), **Commodities** and **Stocks**.
Both new sections suggest a trade only when **the news and the chart point the same way**; they're
read-only for now (place the order in the Groww app).

| Section | Covers | Chart read | News read | Suggestion |
| --- | --- | --- | --- | --- |
| Commodities | MCX crude oil, natural gas, gold, silver (nearest futures contract) | 5-min: price vs 21-EMA, 9-EMA vs 21-EMA, vs today's open | Google News headlines per commodity, last 8 h, word-based tone | Buy call / Buy put (near-the-money option), stop beyond the last 6 candles' extreme, target 1.5x |
| Stocks | All NSE F&O stocks, intraday | from today's open (0.3%+) and place in today's range (top / bottom 30%) | ET / Moneycontrol / Google News headlines naming the company, last 24 h | Buy / Sell intraday, stop at today's low / high (max 3% away), target 1.5x |

Files: `instruments.py` (Groww's instrument list, cached daily), `topic_news.py` (headlines + tone),
`markets.py` (the reads), `sections.py` (the pages).

## Phone and remote access

**Same Wi-Fi:** open the Network URL Streamlit prints (e.g. `http://192.168.x.x:8501`). Allow
Python on *Private networks* if Windows Firewall asks.

**Anywhere (laptop stays at home):**

1. Put `APP_PASSWORD=<something strong>` in `.env`.
2. Install [Tailscale](https://tailscale.com) on the laptop and phone, same account on both.
3. On the laptop, once: `tailscale serve --bg 8501` (on Windows use the full path
   `& "C:\Program Files\Tailscale\tailscale.exe" serve --bg 8501`). It prints an address like
   `https://<laptop>.<tailnet>.ts.net`, private to your devices, and it survives restarts.
4. Open it on the phone with Tailscale on, log in, and **Add to Home screen**.

Keep the laptop plugged in and set to never sleep when plugged in. Some broker apps refuse orders
while a VPN is on; exclude them in Tailscale's app split tunnelling or switch Tailscale off while
placing a trade there.

---

## Using the dashboard

Top to bottom:

| Part | What it shows |
| --- | --- |
| **Top bar** | » left pane (Groww shortcuts, laptop shutdown), 🔔 alerts and orders (top-right) |
| **Index switch + ⟳** | NIFTY (teal) / BANKNIFTY (violet, watermark) and refresh |
| **Live updates** (left pane), **sound alerts** | Live updates: positions every few seconds and analysis every minute; keep on while trading. Turn on sound once per browser so alerts can beep / vibrate / notify |
| **Your open positions** | Verdict (Hold / Tighten / Watch / Book profit / Exit), stop-loss, trailing exit, best so far, suggested exit size, odds of holding, Exit button, stop-loss at Groww (place / keep trailing / cancel), live price tag |
| **Forecast card** | One-line meaning, 15 / 30-min odds, likely move, dip / pop odds, tested accuracy, live record |
| **Next big event** | Next high-impact release and how far away |
| **Trade tabs** | Forecast · Scalp · Up to 30 min · BTST |
| **Signal card** | Buy call / Buy put / No new trade, why, confidence, today's high / low / last / prev close |
| **Contract + cost** | Suggested contract (premium, delta, premium stop-loss / target) beside balance, cost per lot, budget / affordable picks, Buy buttons |
| **Reasons** | Why · Watch out · Holding back |
| **Scalper charts** | CALL premium · spot · PUT premium (1-min candles), premium confirmation line |
| **Market so far** | Day trend, 1-year view, levels to watch, trend by timeframe |
| **Expanders** | Signal log, Forecast model test report, Option chain, Full analysis, AI explanation |
| **Floating buttons** | 📰 News (bottom-left), 🤖 Ask AI (bottom-right) |

---

## Settings (.env)

| Variable | Default | Meaning |
| --- | --- | --- |
| `DATA_MODE` | `groww` | `groww` for real data; `dummy` is synthetic and only for testing code |
| `GROWW_TOTP_KEY`, `GROWW_TOTP_SECRET` | | Groww TOTP login (recommended) |
| `GROWW_API_KEY`, `GROWW_API_SECRET` / `GROWW_ACCESS_TOKEN` | | Alternative logins |
| `ANTHROPIC_API_KEY` | | Claude for chat / explanations / news brief (console.anthropic.com, billed separately from Claude.ai) |
| `ANTHROPIC_MODEL` | `claude-haiku-5-5` | Use `claude-sonnet-5-5` for deeper, slower answers |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | | Fallback if no Anthropic key |
| `APP_PASSWORD` | | Password for the page (needed for phone access and for orders) |
| `AUTO_REFRESH_SECONDS` | `60` | Full analysis refresh interval (the forecast also reads BANKNIFTY↔NIFTY and India VIX 5-min candles here) |
| `FAST_REFRESH_SECONDS` | `3` | Quick price check for open positions (P&L, stops, trailing exit) while the market is open |
| `LOSS_ALERT_RUPEES` | `1000` | Loss alert step per position |
| `ALLOW_ORDERS` | `0` | `1` shows Buy / Exit buttons (with confirm) |
| `ORDER_MAX_LOTS` | `2` | Most lots per order from the dashboard |
| `NIFTY_BUDGET`, `BANKNIFTY_BUDGET` | `5000`, `10000` | Per-lot budget for the "within budget" pick |
| `BROKERAGE_PER_ORDER` | `20` | Used to show P&L after charges (brokerage, STT 0.15% on sell premium, NSE exchange 0.03503%, SEBI, IPFT, GST, stamp duty; rates from groww.in/pricing/futures-and-options) |

Everything else (thresholds, timings, lot sizes) is in `config.py`. Lot sizes: NIFTY 65,
BANKNIFTY 30 (NSE revision for contracts from January 2026).

---

## Files the app writes

All git-ignored, all on your laptop:

| File | What |
| --- | --- |
| `.env` | Your keys and settings |
| `models/` | Trained forecast models and their test reports |
| `forecast_log.csv` | Every live forecast and what happened 15 / 30 min later |
| `signal_log.csv` | Every Buy signal and its outcome (TARGET / STOP / TIMEOUT) |
| `.position_peaks.json` | Best premium and best stop-loss per open position (trailing) |
| `.protections.json` | Stop-loss orders placed at Groww from the dashboard (id, stop, target, trailing on/off) |
| `.cache/` | News feeds (refreshed hourly / every 15–30 min) |
| `.shutdown_schedule.json`, `.shutdown_daily.json` | Laptop shutdown settings |

---

## Troubleshooting

- **Orders fail with "No registered IPs found"**: Groww needs API orders to come from a registered static IP. See [docs/static-ip-setup.md](docs/static-ip-setup.md).


| Message | Fix |
| --- | --- |
| `Non-base32 digit found` | `GROWW_TOTP_KEY` and `GROWW_TOTP_SECRET` are swapped |
| `400 Bad Request` at login | The TOTP key was deleted or replaced: create a fresh one and update `.env` |
| `Access forbidden` | The Groww Trading API plan has lapsed: renew it (keep enough balance for auto-renewal) |
| `No module named 'joblib'` / `'sklearn'` | `pip install -r requirements.txt`, then restart |
| Chat says "Add ANTHROPIC_API_KEY…" | Add the key on its own line in `.env`, save, restart |
| Page on `localhost:8502` | Two copies are running: close them all and start one |
| "No 5-minute candle from today yet" | Normal before 09:20; the price line is live, the signal waits for the first 5-min candle |
| Forecast says "no proven edge" | The model didn't beat a coin flip on recent unseen days; it won't suggest trades until it does |
| News shows "couldn't connect" | The site blocked or timed out; it retries after 10 minutes, everything else keeps working |
| Phone can't open the page | Same Wi-Fi + firewall (home), or Tailscale on and `tailscale serve --bg 8501` (away) |

---

Built with Python, Streamlit, Groww Trade API, scikit-learn and Claude.


## Stock model (Stocks tab)

`stock_model.py` trains one model across all NSE F&O stocks on Groww's daily candles (two years,
kept in `history/stocks/`): will the stock close above today's open, judged from the days before
(1/5/20-day returns, distance from the 20/50-day averages, position in the 20-day range, yesterday's
candle and volume), today's gap, and yesterday's breadth across the list. Logistic regression vs
gradient-boosted trees vs a blend, picked on a walk-forward test of unseen days. Its view counts in
the Strong / Fair / Weaker grade only if the day-resampled AUC (5th percentile) is above 0.52;
otherwise the Stocks tab says "no proven edge". `retrain.bat` runs it after `forecast.py`; the
first run takes several minutes (about 1,000 Groww calls). Run it now with `python stock_model.py`.
