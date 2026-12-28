"""
A model for F&O stocks, trained across all of them on Groww's daily candles.

Question it answers: will the stock close above or below today's open? (an intraday trade's
direction). It is asked at the open, so it only uses what is known then: the trend of the days
before (1/5/20-day returns, distance from the 20/50-day averages, where yesterday closed in its
20-day range, yesterday's candle, volume against its average), today's gap from yesterday's close,
and how the whole F&O list did yesterday (breadth).

One model for all ~230 stocks gets far more examples than one index has. It is held to the same
rule as the NIFTY model: walk-forward test on days it never saw, and its view is shown only if it
beats a coin flip with room to spare (day-resampled AUC, 5th percentile, above 0.52). Otherwise the
dashboard says "no proven edge" and the grade ignores it.

Train after the close:  python stock_model.py      (retrain.bat runs it after forecast.py)
History is kept in history/stocks/<SYMBOL>.csv.gz and topped up each run.
"""

import json
import time
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
HIST = ROOT / "history" / "stocks"
MODEL = ROOT / "models" / "STOCKS.joblib"
REPORT = ROOT / "models" / "STOCKS_report.json"
YEARS = 2
CHUNK_DAYS = 170        # daily candles fetched in pieces (Groww limits the range per call)
MIN_EDGE = 0.52         # day-resampled AUC (5th percentile) needed before the model's view is used

FEATURES = ["ret1", "ret5", "ret20", "d_ma20", "d_ma50", "pos20", "body1", "range1", "vol_ratio", "gap",
            "atr_pct", "mkt_ret1", "mkt_breadth", "rel5"]


# ---------------- history ----------------

def _fetch(provider, sym, start, end):
    import data_provider as dp
    out = []
    t = start
    while t < end:
        t2 = min(t + timedelta(days=CHUNK_DAYS), end)
        try:
            r = provider._call("get_historical_candles", exchange=provider._const("EXCHANGE_NSE", "NSE"),
                               segment=provider._const("SEGMENT_CASH", "CASH"), groww_symbol=f"NSE-{sym}",
                               start_time=t.strftime("%Y-%m-%d 09:00:00"), end_time=t2.strftime("%Y-%m-%d 16:00:00"),
                               candle_interval=provider._interval(1440)) or {}
            d = dp._groww_candles_to_df(r.get("candles") or [])
            if len(d):
                out.append(d)
        except Exception as exc:
            print(f"  {sym}: {str(exc)[:100]}")
        t = t2 + timedelta(days=1)
    if not out:
        return pd.DataFrame()
    d = pd.concat(out)
    ts = pd.to_datetime(d["timestamp"])
    if ts.dt.tz is not None:
        ts = ts.dt.tz_localize(None)
    d["date"] = ts.dt.normalize()
    keep = [c for c in ("date", "open", "high", "low", "close", "volume") if c in d]
    return d[keep].drop_duplicates("date").sort_values("date")


def update_history(provider, syms, today):
    """Top up history/stocks/<SYM>.csv.gz to yesterday (two years the first time)."""
    HIST.mkdir(parents=True, exist_ok=True)
    end = pd.Timestamp(today) - pd.Timedelta(days=1)       # up to yesterday: today isn't finished
    for i, s in enumerate(syms):
        path = HIST / f"{s}.csv.gz"
        old = pd.read_csv(path, parse_dates=["date"]) if path.exists() else pd.DataFrame()
        start = (old["date"].max() + pd.Timedelta(days=1)) if len(old) else end - pd.Timedelta(days=365 * YEARS)
        if start > end:
            continue
        new = _fetch(provider, s, start.to_pydatetime(), end.to_pydatetime())
        d = pd.concat([old, new]).drop_duplicates("date").sort_values("date") if len(new) else old
        if len(d):
            d.to_csv(path, index=False)
        if i % 25 == 0:
            print(f"  history {i + 1}/{len(syms)}")


def load_history(syms=None):
    out = {}
    for p in sorted(HIST.glob("*.csv.gz")):
        s = p.name[:-7]
        if syms is None or s in syms:
            try:
                d = pd.read_csv(p, parse_dates=["date"])
                if len(d) >= 60:
                    out[s] = d
            except Exception:
                continue
    return out


# ---------------- features ----------------

def _per_stock(d):
    d = d.sort_values("date").reset_index(drop=True).copy()
    c, o, h, l = d["close"], d["open"], d["high"], d["low"]
    pc = c.shift(1)                                   # yesterday's close (known at today's open)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    atr = tr.rolling(14).mean().shift(1)
    f = pd.DataFrame({"date": d["date"]})
    f["ret1"] = c.shift(1) / c.shift(2) - 1
    f["ret5"] = c.shift(1) / c.shift(6) - 1
    f["ret20"] = c.shift(1) / c.shift(21) - 1
    f["d_ma20"] = c.shift(1) / c.rolling(20).mean().shift(1) - 1
    f["d_ma50"] = c.shift(1) / c.rolling(50).mean().shift(1) - 1
    hi20, lo20 = h.rolling(20).max().shift(1), l.rolling(20).min().shift(1)
    f["pos20"] = (c.shift(1) - lo20) / (hi20 - lo20).replace(0, np.nan)
    f["body1"] = (c.shift(1) - o.shift(1)) / atr
    f["range1"] = (h.shift(1) - l.shift(1)) / atr
    if "volume" in d:
        v = d["volume"].astype(float)
        f["vol_ratio"] = v.shift(1) / v.rolling(20).mean().shift(1)
    else:
        f["vol_ratio"] = np.nan
    f["gap"] = o / pc - 1
    f["atr_pct"] = atr / pc
    f["y"] = (c > o).astype(float)                    # closed above its open
    # No answer where the open or close is missing (Groww's daily candles leave the open empty on many
    # days) or unchanged: counting those as "didn't rise" taught the model that a missing open means down
    f.loc[(c == o) | o.isna() | c.isna(), "y"] = np.nan
    return f


def build(hist):
    rows = []
    for s, d in hist.items():
        f = _per_stock(d)
        f["symbol"] = s
        rows.append(f)
    if not rows:
        return pd.DataFrame()
    X = pd.concat(rows, ignore_index=True)
    # The whole list yesterday: average return and share of stocks up (breadth)
    by_day = X.groupby("date").agg(mkt_ret1=("ret1", "mean"), mkt_breadth=("ret1", lambda r: float((r > 0).mean())))
    X = X.join(by_day, on="date")
    m5 = X.groupby("date")["ret5"].transform("mean")
    X["rel5"] = X["ret5"] - m5                        # stronger or weaker than the rest over 5 days
    return X


def with_ai(X, extra_dates=()):
    """Join the AI's pre-open news reading per stock and day (ai_news log): ai_news = signed strength of
    headlines with a reason, ai_n = how many. 0 where there was none. Returns (X, days of AI log)."""
    import ai_news
    sessions = sorted(set(pd.to_datetime(X["date"]).tolist()) | set(pd.to_datetime(list(extra_dates)).tolist()))
    try:
        a = ai_news.daily_features(sessions)
    except Exception:
        a = pd.DataFrame(columns=["date", "symbol", "ai_news", "ai_n"])
    days = int(a["date"].nunique()) if len(a) else 0
    if len(a):
        a["date"] = pd.to_datetime(a["date"])
        X = X.merge(a, on=["date", "symbol"], how="left")
    else:
        X = X.assign(ai_news=np.nan, ai_n=np.nan)
    X[["ai_news", "ai_n"]] = X[["ai_news", "ai_n"]].fillna(0)
    return X, days


AI_MIN_DAYS = 30     # days of AI news log before the model may use it


# ---------------- training ----------------

def train(provider=None, today=None):
    import joblib
    from sklearn.metrics import roc_auc_score
    import forecast
    import instruments
    from data_provider import get_provider, now_ist

    provider = provider or get_provider()
    today = today or now_ist().date()
    lst = instruments.fno_stocks(instruments.load(provider))
    syms = [s for s, _ in lst]
    print(f"Stocks: {len(syms)} F&O stocks; reading daily candles from Groww...")
    update_history(provider, syms, today)
    X = build(load_history(set(syms)))
    X = X[X["date"] < pd.Timestamp(today)].dropna(subset=["y", "gap", "ret20", "d_ma50", "atr_pct"])
    if len(X) < 5000:
        rep = {"trained": str(today), "edge": False, "rows": int(len(X)),
               "message": "Not enough daily history yet to train the stock model."}
        REPORT.write_text(json.dumps(rep, indent=1))
        print(rep["message"])
        return rep
    X, ai_days = with_ai(X)
    feats = FEATURES + (["ai_news", "ai_n"] if ai_days >= AI_MIN_DAYS else [])
    X = X.sort_values("date").reset_index(drop=True)
    dates = X["date"].values
    y = X["y"].values.astype(int)
    F = X[feats].replace([np.inf, -np.inf], np.nan).values
    base = float(y.mean())
    if not 0.3 <= base <= 0.7:
        # a healthy market closes above its open roughly half the days; far from that means bad data
        rep = {"trained": str(today), "edge": False, "rows": int(len(X)), "base_rate_up": round(base, 3),
               "message": f"Stock model not trained: the daily candles look wrong ({base:.0%} of days closed above "
                          "their open, expected about half). The grade ignores it."}
        REPORT.write_text(json.dumps(rep, indent=1))
        MODEL.unlink(missing_ok=True)
        print(rep["message"])
        return rep
    preds, mask = forecast.walk_forward(F, y, dates, n_folds=4)
    scores = {}
    for k, p in preds.items():
        m = mask & ~np.isnan(p)
        if m.sum():
            scores[k] = round(float(roc_auc_score(y[m], p[m])), 4)
    best = max(scores, key=scores.get)
    m = mask & ~np.isnan(preds[best])
    low = forecast.day_bootstrap_auc(y[m], preds[best][m], dates[m])
    hit = float(((preds[best][m] > 0.5) == y[m]).mean())
    test_days = len(set(dates[m]))
    edge = bool(low is not None and low == low and low > MIN_EDGE and scores[best] < 0.75)   # >0.75 = a leak, not skill
    kinds = ("logistic", "trees") if best == "blend" else (best,)
    models = {k: forecast._fit(k, F, y) for k in kinds}
    joblib.dump({"models": models, "features": feats, "kind": best}, MODEL)
    # How often the AI's pre-open news direction matched the day (close vs open), on all logged days
    has = X["ai_n"] > 0
    ai_hit = float(((X.loc[has, "ai_news"] > 0) == (X.loc[has, "y"] == 1)).mean()) if has.sum() else None
    ai_line = (f" AI news (pre-open, {int(has.sum())} cases over {ai_days} days): direction right {ai_hit:.0%}"
               + ("; used as a model feature." if "ai_news" in feats else f"; joins the model after {AI_MIN_DAYS} days.")
               if ai_hit is not None else " AI news: no logged pre-open news yet.")
    rep = {"trained": str(today), "rows": int(len(X)), "stocks": int(X["symbol"].nunique()),
           "from": str(pd.Timestamp(dates[0]).date()), "to": str(pd.Timestamp(dates[-1]).date()),
           "model": best, "auc": scores, "auc_low5": low, "hit_rate": round(hit, 3),
           "base_rate_up": round(float(y[m].mean()), 3), "test_days": test_days, "edge": edge,
           "message": (f"Stock model ({best}): AUC {scores[best]:.3f} on {test_days} unseen days "
                       f"(worst case {(low if low == low else 0):.3f}); right {hit:.0%} of the time. "
                       + ("Used in the trade grade." if edge else "No proven edge, so the grade ignores it.") + ai_line),
           "features": feats, "ai_days": ai_days, "ai_hit": ai_hit}
    REPORT.write_text(json.dumps(rep, indent=1))
    print(rep["message"])
    return rep


# ---------------- live use ----------------

_CACHE = {}


def report():
    try:
        return json.loads(REPORT.read_text())
    except (OSError, ValueError):
        return None


def live_probs(today_bars, today):
    """{symbol: P(closes above today's open)} for stocks with history, using today's open; plus the report.
    today_bars: {symbol: {"open": ...}}. Empty if there is no trained model."""
    import joblib
    rep = report()
    if not rep or not MODEL.exists():
        return {}, rep
    # A model from before the missing-open fix (AUC ~1.0, a leak) gives meaningless numbers: show none
    best = max((rep.get("auc") or {"x": 0.5}).values())
    if best >= 0.75 or not 0.3 <= (rep.get("base_rate_up") or 0.5) <= 0.7:
        return {}, dict(rep, message="Stock model: the last training used faulty daily data; it is retrained "
                                     "after today's close (15:45). Until then it isn't shown.")
    key = (str(today), sum(1 for b in today_bars.values() if (b or {}).get("open")))   # redo once opens arrive
    if _CACHE.get("key") != key:
        try:
            bundle = joblib.load(MODEL)
            hist = load_history()
            # a row for today per stock: yesterday's candles plus today's open
            add = {}
            for s, d in hist.items():
                b = today_bars.get(s) or {}
                if b.get("open"):
                    add[s] = pd.concat([d, pd.DataFrame([{"date": pd.Timestamp(today), "open": b["open"],
                                                          "high": np.nan, "low": np.nan, "close": np.nan}])],
                                       ignore_index=True)
            X = build(add)
            if "ai_news" in bundle["features"]:
                X, _ = with_ai(X, [pd.Timestamp(today)])
            X = X[X["date"] == pd.Timestamp(today)]
            F = X[bundle["features"]].replace([np.inf, -np.inf], np.nan).values
            ps = np.mean([m.predict_proba(F)[:, 1] for m in bundle["models"].values()], axis=0) if len(X) else []
            _CACHE.update(key=key, probs=dict(zip(X["symbol"], (float(p) for p in ps))))
        except Exception as exc:
            _CACHE.update(key=key, probs={}, error=str(exc)[:120])
    return _CACHE.get("probs") or {}, rep


if __name__ == "__main__":
    t0 = time.time()
    train()
    print(f"done in {time.time() - t0:.0f} s")
