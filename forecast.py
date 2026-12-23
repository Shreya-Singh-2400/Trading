"""
Forecast model: what is likely to happen next, learned from Groww history.

It is trained on months of 5-minute candles of the index (plus daily candles
for yesterday's levels) and answers, for the latest completed candle:

  - p_up_15 / p_up_30   chance the index is higher in 15 / 30 minutes
  - q20 / q50 / q80     30-minute move (points) at the 20th / 50th / 80th percentile
  - p_drop_10 / p_rise_10
                        chance of a pullback of at least half a 5-min ATR
                        against a call / put within the next 10 minutes

Inputs ("features") combine all the approaches used elsewhere in the app:
EMAs 9/21/50, RSI, MACD, ADX / DI, Bollinger position, VWAP distance,
momentum over 5 min to 3 hours, volatility, distance from yesterday's high /
low / open / close, the first 5-minute candle's high / low / middle (opening
range) and whether it has broken, the gap, how much of a typical day's range
is used, time of day and day of week. The model learns how much each matters.

Honesty built in:
  - Every number shown is checked on the most recent days the model was NOT
    trained on (walk-forward: train on older days, test on the newest).
  - Probabilities come from models fitted on log-loss, so they are
    calibrated by construction (a 60% forecast should come true ~60% of the
    time); the Brier score on the test days checks it.
  - If the test shows no edge over a coin flip (AUC < 0.52), the forecast is
    marked "no proven edge" and does not suggest trades.
  - Retrained automatically once a day after the close, so it keeps up.
"""

import json
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

import config
from indicators import compute_all

MODEL_DIR = Path(__file__).resolve().parent / "models"
BAR_MIN = 5
HORIZONS = {"15": 3, "30": 6}          # bars ahead
PULLBACK_BARS = 2                      # 10 minutes
MIN_EDGE_AUC = 0.52
TRAIN_DAYS = 365                       # older chunks Groww doesn't keep are skipped


# ============================================================
# Features
# ============================================================

FEATURES = [
    "r1", "r3", "r6", "r12", "r36", "vol12", "range12_atr",
    "ema9_21_atr", "close_ema21_atr", "close_ema50_atr", "ema21_slope",
    "rsi", "macd_hist_atr", "adx", "di_diff", "bb_pos", "vwap_atr",
    "pdh_atr", "pdl_atr", "pdo_atr", "pdc_atr", "above_pdh", "below_pdl",
    "or_high_atr", "or_low_atr", "or_mid_atr", "or_break",
    "gap_pct", "day_range_used", "day_ret", "mins", "dow",
]
# Extra inputs, each used only if its data is there for most of the history
OTHER_FEATURES = ["oth_r1", "oth_r3", "oth_r6", "oth_r12", "oth_day_ret", "oth_ema21_atr", "rel_r6", "rel_day"]
VIX_FEATURES = ["vix", "vix_chg6", "vix_vs20d", "vix_day_chg"]
GROUPS = {"base": FEATURES, "other_index": OTHER_FEATURES, "vix": VIX_FEATURES}
OTHER = {"NIFTY": "BANKNIFTY", "BANKNIFTY": "NIFTY"}


def _align(df, other, cols):
    """Attach `other`'s columns as of each candle (same 5-minute stamp, or the last one before it)."""
    o = other[["timestamp"] + cols].copy()
    o["timestamp"] = pd.to_datetime(o["timestamp"])
    o = o.sort_values("timestamp")
    out = pd.merge_asof(df.sort_values("timestamp"), o, on="timestamp", direction="backward",
                        tolerance=pd.Timedelta(minutes=5))
    return out


def _extra_features(df, extra):
    """NIFTY<->BANKNIFTY and India VIX features; NaN where that data is missing."""
    extra = extra or {}
    oth = extra.get("other")
    if oth is not None and len(oth):
        o = oth.copy()
        o["timestamp"] = pd.to_datetime(o["timestamp"])
        o = o.sort_values("timestamp").reset_index(drop=True)
        oc = o["close"]
        for n in (1, 3, 6, 12):
            o[f"oth_r{n}"] = np.log(oc / oc.shift(n)) * 1e4
        o["date"] = o["timestamp"].dt.date
        prev_close = o.groupby("date")["close"].last().shift(1)
        o["oth_day_ret"] = (oc / o["date"].map(prev_close) - 1) * 100
        tr = (o["high"] - o["low"]).rolling(14).mean().replace(0, np.nan)
        o["oth_ema21_atr"] = (oc - oc.ewm(span=21, adjust=False).mean()) / tr
        df = _align(df, o, ["oth_r1", "oth_r3", "oth_r6", "oth_r12", "oth_day_ret", "oth_ema21_atr"])
        df["rel_r6"] = df["r6"] - df["oth_r6"]          # leading or lagging the other index
        df["rel_day"] = df["day_ret"] - df["oth_day_ret"]
    else:
        for k in OTHER_FEATURES:
            df[k] = np.nan
    vix = extra.get("vix")
    if vix is not None and len(vix):
        v = vix.copy()
        v["timestamp"] = pd.to_datetime(v["timestamp"])
        v = v.sort_values("timestamp").reset_index(drop=True)
        v["vix"] = v["close"]
        v["vix_chg6"] = v["close"] - v["close"].shift(6)
        v["date"] = v["timestamp"].dt.date
        day_close = v.groupby("date")["close"].last()
        avg20 = day_close.rolling(20, min_periods=5).mean().shift(1)
        v["vix_vs20d"] = v["close"] / v["date"].map(avg20) - 1
        v["vix_day_chg"] = v["close"] - v["date"].map(day_close.shift(1))
        df = _align(df, v, VIX_FEATURES)
    else:
        for k in VIX_FEATURES:
            df[k] = np.nan
    return df.reset_index(drop=True)


def _daily_from_intraday(df):
    d = df.copy()
    d["date"] = pd.to_datetime(d["timestamp"]).dt.date
    g = d.groupby("date").agg(open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last"))
    return g


def build_features(df5, daily=None, extra=None):
    """One row of features per 5-minute candle; only uses information up to that candle's close."""
    df = df5.copy().reset_index(drop=True)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = compute_all(df)
    c = df["close"]
    atr = df["atr"].replace(0, np.nan).bfill()
    df["date"] = df["timestamp"].dt.date

    for n in (1, 3, 6, 12, 36):
        df[f"r{n}"] = np.log(c / c.shift(n)) * 1e4               # basis points
    df["vol12"] = np.log(c / c.shift(1)).rolling(12).std() * 1e4
    df["range12_atr"] = (df["high"].rolling(12).max() - df["low"].rolling(12).min()) / atr
    df["ema9_21_atr"] = (df["ema_fast"] - df["ema_slow"]) / atr
    df["close_ema21_atr"] = (c - df["ema_slow"]) / atr
    df["close_ema50_atr"] = (c - df["ema_50"]) / atr
    df["ema21_slope"] = (df["ema_slow"] - df["ema_slow"].shift(3)) / atr
    df["macd_hist_atr"] = df["macd_histogram"] / atr
    df["di_diff"] = df["plus_di"] - df["minus_di"]
    width = (df["bb_upper"] - df["bb_lower"]).replace(0, np.nan)
    df["bb_pos"] = (c - df["bb_middle"]) / width
    df["vwap_atr"] = (c - df["vwap"]) / atr

    # Yesterday's levels: from daily candles if given, else from the intraday data itself
    days = _daily_from_intraday(df) if daily is None or len(daily) == 0 else (
        daily.assign(date=pd.to_datetime(daily["timestamp"]).dt.date).set_index("date")[["open", "high", "low", "close"]]
    )
    days = days[~days.index.duplicated(keep="last")].sort_index()     # one row per date, or the join adds rows
    prev = days.shift(1).rename(columns=lambda k: f"pd_{k}")
    avg_range = (days["high"] - days["low"]).rolling(20, min_periods=5).mean().shift(1).rename("avg_range")
    df = df.join(prev, on="date").join(avg_range, on="date")
    for k, name in (("high", "pdh"), ("low", "pdl"), ("open", "pdo"), ("close", "pdc")):
        df[f"{name}_atr"] = (c - df[f"pd_{k}"]) / atr
    df["above_pdh"] = (c > df["pd_high"]).astype(float)
    df["below_pdl"] = (c < df["pd_low"]).astype(float)

    # First 5-minute candle of the day (opening range): high, low, middle, and whether it broke
    first = df.groupby("date").agg(or_high=("high", "first"), or_low=("low", "first"), day_open=("open", "first"))
    df = df.join(first, on="date")
    or_mid = (df["or_high"] + df["or_low"]) / 2
    df["or_high_atr"] = (c - df["or_high"]) / atr
    df["or_low_atr"] = (c - df["or_low"]) / atr
    df["or_mid_atr"] = (c - or_mid) / atr
    df["or_break"] = np.where(c > df["or_high"], 1.0, np.where(c < df["or_low"], -1.0, 0.0))

    df["gap_pct"] = (df["day_open"] / df["pd_close"] - 1) * 100
    day_hi = df.groupby("date")["high"].cummax()
    day_lo = df.groupby("date")["low"].cummin()
    df["day_range_used"] = (day_hi - day_lo) / df["avg_range"]
    df["day_ret"] = (c / df["pd_close"] - 1) * 100
    df["mins"] = (df["timestamp"].dt.hour * 60 + df["timestamp"].dt.minute + BAR_MIN) - (9 * 60 + 15)
    df["dow"] = df["timestamp"].dt.weekday
    df["atr_pts"] = atr
    return _extra_features(df, extra)


def add_labels(df):
    """What actually happened next (for training only). Never crosses into the next day."""
    c = df["close"]
    same = lambda n: df["date"].shift(-n) == df["date"]
    for name, n in HORIZONS.items():
        fwd = c.shift(-n) - c
        df[f"fwd_{name}"] = fwd.where(same(n))
        df[f"up_{name}"] = (fwd > 0).astype(float).where(same(n))
    lows = pd.concat([df["low"].shift(-k) for k in range(1, PULLBACK_BARS + 1)], axis=1).min(axis=1)
    highs = pd.concat([df["high"].shift(-k) for k in range(1, PULLBACK_BARS + 1)], axis=1).max(axis=1)
    ok = same(PULLBACK_BARS)
    df["drop_10"] = ((c - lows) >= 0.5 * df["atr_pts"]).astype(float).where(ok)
    df["rise_10"] = ((highs - c) >= 0.5 * df["atr_pts"]).astype(float).where(ok)
    return df


# ============================================================
# Training with walk-forward testing
# ============================================================

class Blend:
    """Average of the probabilities of several fitted models."""
    def __init__(self, models):
        self.models = models

    def predict_proba(self, X):
        return np.mean([m.predict_proba(X) for m in self.models], axis=0)


def _candidates():
    """Model types tried for each question; the best on held-out days is kept."""
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    # Both are fitted on log-loss, so their probabilities are calibrated by construction;
    # the test report's Brier score checks it.
    def logistic():   # steady, hard to overfit: good when the signal is weak
        return make_pipeline(SimpleImputer(), StandardScaler(), LogisticRegression(C=0.05, max_iter=2000))

    def trees():      # finds combinations (e.g. "above yesterday's high AND late in the day")
        return HistGradientBoostingClassifier(max_depth=3, learning_rate=0.04, max_iter=200,
                                              min_samples_leaf=80, l2_regularization=2.0)

    return {"logistic": logistic, "trees": trees, "blend": None}


def _fit(kind, X, y, w=None):
    m = _candidates()[kind]()
    if w is None:
        return m.fit(X, y)
    if kind == "logistic":
        return m.fit(X, y, logisticregression__sample_weight=w)
    return m.fit(X, y, sample_weight=w)


def _make(kind, X, y, w=None):
    if kind == "blend":
        return Blend([_fit("logistic", X, y, w), _fit("trees", X, y, w)])
    return _fit(kind, X, y, w)


def _ages(dates, ref):
    """Age in days of each row's date, counted back from ref."""
    d = pd.to_datetime(pd.Series(dates)).to_numpy()
    return (np.datetime64(pd.Timestamp(ref)) - d) / np.timedelta64(1, "D")


def recency_weights(dates, ref, half_life):
    """1 for today, 0.5 for a day half_life days old, 0.25 for twice that... (recent market counts most)."""
    if not half_life:
        return None
    return np.power(0.5, np.clip(_ages(dates, ref), 0, None) / half_life)


# How much history each training run may use: "recent" = only the last year, equally weighted;
# "all_years" = everything since 2020, older days fading (half-life HALF_LIFE_DAYS).
# Both are tested on the same unseen days and the better one is kept.
HISTORY_CHOICES = {"recent": {"lookback": 365, "half_life": None},
                   "all_years": {"lookback": None, "half_life": 365}}


def walk_forward(X, y, dates, n_folds=4, lookback=None, half_life=None, kinds=("logistic", "trees")):
    """
    Out-of-sample predictions for the newest days: the days are split into
    blocks; each block is predicted by models trained only on the days before
    it (optionally only the last `lookback` days, optionally weighted toward
    recent days). Returns {kind: predictions}, the mask of predicted rows.
    The test blocks depend only on the dates, so different history choices are
    scored on exactly the same unseen days.
    """
    days = sorted(set(dates))
    block = max(5, min(60, len(days) // 10))
    starts = [days[-block * k] for k in range(n_folds, 0, -1) if block * k < len(days) - 10]
    mask = np.zeros(len(y), bool)
    preds = {k: np.full(len(y), np.nan) for k in (*kinds, "blend")}
    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else None
        tr = dates < start
        if lookback:
            tr &= _ages(dates, start) <= lookback
        te = (dates >= start) & ((dates < end) if end is not None else True)
        if tr.sum() < 500 or te.sum() == 0:
            continue
        w = recency_weights(dates[tr], start, half_life)
        for k in kinds:
            preds[k][te] = _fit(k, X[tr], y[tr], w).predict_proba(X[te])[:, 1]
        if len(kinds) > 1:
            preds["blend"][te] = np.mean([preds[k][te] for k in kinds], axis=0)
        mask |= te
    return preds, mask


def day_bootstrap_auc(y, p, dates, n=400, seed=7):
    """5th percentile of AUC when whole days are resampled (honest about overlap within a day)."""
    from sklearn.metrics import roc_auc_score
    rng = np.random.default_rng(seed)
    days = np.array(sorted(set(dates)))
    idx = {d: np.where(dates == d)[0] for d in days}
    vals = []
    for _ in range(n):
        pick = np.concatenate([idx[d] for d in rng.choice(days, len(days))])
        try:
            vals.append(roc_auc_score(y[pick], p[pick]))
        except ValueError:
            continue
    return round(float(np.percentile(vals, 5)), 3) if vals else None


def _quantile(alpha):
    from sklearn.ensemble import HistGradientBoostingRegressor
    return HistGradientBoostingRegressor(loss="quantile", quantile=alpha, max_depth=3, learning_rate=0.05,
                                         max_iter=200, min_samples_leaf=60)


def _scores(y, p):
    from sklearn.metrics import brier_score_loss, roc_auc_score
    y, p = np.asarray(y), np.asarray(p)
    out = {"n": int(len(y)), "base_rate": round(float(y.mean()), 3),
           "accuracy": round(float(((p >= 0.5) == (y == 1)).mean()), 3),
           "brier": round(float(brier_score_loss(y, p)), 4)}
    try:
        out["auc"] = round(float(roc_auc_score(y, p)), 3)
    except ValueError:
        out["auc"] = None
    # How often it's right when it's confident, and how often it is that confident
    for thr in (0.55, 0.6, 0.65):
        sure = (p >= thr) | (p <= 1 - thr)
        if sure.sum() >= 20:
            right = ((p[sure] >= 0.5) == (y[sure] == 1)).mean()
            out[f"hit_at_{int(thr * 100)}"] = round(float(right), 3)
            out[f"coverage_at_{int(thr * 100)}"] = round(float(sure.mean()), 3)
    return out


def train(symbol, df5, daily=None, extra=None):
    """Train all models for one index; returns (bundle, report)."""
    import joblib  # noqa: F401  (checked early so a missing install fails clearly)

    data = add_labels(build_features(df5, daily, extra))
    data = data.dropna(subset=FEATURES + ["fwd_30", "up_30", "up_15", "drop_10", "rise_10"])
    # Use an extra input group only if it's there for 80%+ of the candles
    used = ["base"] + [g for g in ("other_index", "vix") if data[GROUPS[g]].notna().all(axis=1).mean() >= 0.8]
    feats = [f for g in used for f in GROUPS[g]]
    days = sorted(data["date"].unique())
    if len(days) < 25:
        raise RuntimeError(f"Only {len(days)} days of 5-minute history; need at least 25 to train.")

    X = data[feats].to_numpy(float)
    dates = data["date"].to_numpy()
    report = {"symbol": symbol, "inputs": used, "trained_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
              "days": len(days), "first_day": str(days[0]), "last_day": str(days[-1]), "rows": int(len(data))}

    # 0) How much history to learn from: last year only, or all years with older days fading.
    #    Decided on the 30-minute question, on the same unseen days, with the steady (logistic) model.
    from sklearn.metrics import roc_auc_score
    hist_scores = {}
    y30 = data["up_30"].to_numpy()
    for name, cfg in HISTORY_CHOICES.items():
        if cfg["lookback"] is None and (days[-1] - days[0]).days < 500:
            continue        # not much more than a year stored: nothing extra to weigh
        p, m = walk_forward(X, y30, dates, lookback=cfg["lookback"], half_life=cfg["half_life"], kinds=("logistic",))
        if m.any():
            hist_scores[name] = round(float(roc_auc_score(y30[m], p["logistic"][m])), 4)
    history = max(hist_scores, key=hist_scores.get) if hist_scores else "recent"
    cfg = HISTORY_CHOICES[history]
    keep = np.ones(len(data), bool) if not cfg["lookback"] else _ages(dates, days[-1]) <= cfg["lookback"]
    report["history"] = {"used": history, "test_auc_30": hist_scores, "years_stored": round((days[-1] - days[0]).days / 365, 1),
                         "half_life_days": cfg["half_life"]}
    data, X, dates = data[keep].reset_index(drop=True), X[keep], dates[keep]
    days = sorted(set(dates))
    report.update({"days": len(days), "first_day": str(days[0]), "rows": int(len(data))})
    lb, hl = None, cfg["half_life"]

    # 1) Walk-forward test: every number below comes from days the model had not seen
    chosen, oos = {}, {}
    mask = None
    for target in ("up_15", "up_30", "drop_10", "rise_10"):
        y = data[target].to_numpy()
        preds, mask = walk_forward(X, y, dates, lookback=lb, half_life=hl)
        aucs = {k: round(float(roc_auc_score(y[mask], v[mask])), 3) for k, v in preds.items()}
        kind = max(aucs, key=aucs.get)
        chosen[target], oos[target] = kind, preds[kind]
        report[target] = {**_scores(y[mask], preds[kind][mask]), "model": kind, "model_aucs": aucs,
                          "auc_low_5pct": day_bootstrap_auc(y[mask], preds[kind][mask], dates[mask])}
    report["test_days"] = int(len(set(dates[mask])))
    report["train_days"] = len(days) - report["test_days"]

    # 30-minute range (quantiles), tested the same way on the last fold
    days_m = sorted(set(dates[mask]))
    cut = days_m[len(days_m) // 2] if days_m else days[-10]
    tr, te = dates < cut, dates >= cut
    y30 = data["fwd_30"].to_numpy()
    wq = recency_weights(dates[tr], cut, hl)
    pr = {a: _quantile(a).fit(X[tr], y30[tr], sample_weight=wq).predict(X[te]) for a in (0.2, 0.5, 0.8)}
    report["range_30"] = {
        "inside_20_80": round(float(((y30[te] >= pr[0.2]) & (y30[te] <= pr[0.8])).mean()), 3),
        "median_abs_error": round(float(np.median(np.abs(y30[te] - pr[0.5]))), 2),
    }

    # Per horizon: the lowest confidence at which calls were right at least 56%
    # of the time on 10%+ of the unseen candles, and whether there's an edge
    report["horizons"] = {}
    for h in ("15", "30"):
        ph, yh = oos[f"up_{h}"][mask], data[f"up_{h}"].to_numpy()[mask]
        threshold = None
        for thr in np.arange(0.54, 0.71, 0.01):
            sure = (ph >= thr) | (ph <= 1 - thr)
            if sure.mean() >= 0.10 and ((ph[sure] >= 0.5) == (yh[sure] == 1)).mean() >= 0.56:
                threshold = round(float(thr), 2)
                break
        r = report[f"up_{h}"]
        edge = bool((r.get("auc") or 0) >= MIN_EDGE_AUC and (r.get("auc_low_5pct") or 0) > 0.5 and threshold)
        sure = (ph >= threshold) | (ph <= 1 - threshold) if threshold else np.zeros(len(ph), bool)
        report["horizons"][h] = {
            "threshold": threshold, "has_edge": edge,
            "hit_when_confident": round(float(((ph[sure] >= 0.5) == (yh[sure] == 1)).mean()), 3) if sure.any() else None,
            "share_confident": round(float(sure.mean()), 3),
        }
    edged = [h for h in ("30", "15") if report["horizons"][h]["has_edge"]]
    report["trade_horizon"] = edged[0] if edged else None
    report["has_edge"] = bool(edged)
    report["pullback_edge"] = bool((report["drop_10"].get("auc_low_5pct") or 0) > 0.5
                                   and (report["rise_10"].get("auc_low_5pct") or 0) > 0.5)

    # 2) Final models on all days (used live)
    X_all = X
    w_all = recency_weights(dates, days[-1], hl)
    bundle = {"features": feats, "report": report}
    for target in ("up_15", "up_30", "drop_10", "rise_10"):
        bundle[target] = _make(chosen[target], X_all, data[target].to_numpy(), w_all)
    for a in (0.2, 0.5, 0.8):
        bundle[f"q{int(a * 100)}"] = _quantile(a).fit(X_all, data["fwd_30"].to_numpy(), sample_weight=w_all)
    return bundle, report


def save(symbol, bundle):
    import joblib
    MODEL_DIR.mkdir(exist_ok=True)
    joblib.dump(bundle, MODEL_DIR / f"{symbol}.joblib")
    (MODEL_DIR / f"{symbol}_report.json").write_text(json.dumps(bundle["report"], indent=1, default=str))


_LOADED = {}


def load(symbol):
    """The trained bundle for this index, or None. Reloaded when the file changes."""
    path = MODEL_DIR / f"{symbol}.joblib"
    if not path.exists():
        return None
    mtime = path.stat().st_mtime
    hit = _LOADED.get(symbol)
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        import joblib
        bundle = joblib.load(path)
    except Exception:
        return None
    _LOADED[symbol] = (mtime, bundle)
    return bundle


# ============================================================
# Live prediction
# ============================================================

def predict(symbol, last_5m, daily=None, extra=None):
    """Forecast for the latest completed 5-minute candle, or None if no model yet."""
    bundle = load(symbol)
    if bundle is None or last_5m is None or len(last_5m) < 60:
        return None
    feats = build_features(last_5m.tail(400), daily, extra)
    for k in bundle["features"]:
        if k not in feats:
            feats[k] = np.nan
    row = feats.iloc[[-1]][bundle["features"]]
    # Missing extras (e.g. VIX didn't load this minute) stay NaN: the imputer / trees handle them
    base = [k for k in bundle["features"] if k in FEATURES]
    row[base] = row[base].fillna(0.0)
    X = row.to_numpy(float)
    out = {k: float(bundle[k].predict_proba(X)[0, 1]) for k in ("up_15", "up_30", "drop_10", "rise_10")}
    out.update({k: float(bundle[k].predict(X)[0]) for k in ("q20", "q50", "q80")})
    out["asof"] = str(feats["timestamp"].iloc[-1] + pd.Timedelta(minutes=BAR_MIN))
    out["spot"] = float(feats["close"].iloc[-1])
    out["atr"] = float(feats["atr_pts"].iloc[-1])
    out["opening_range"] = {
        "high": float(feats["or_high"].iloc[-1]), "low": float(feats["or_low"].iloc[-1]),
        "mid": float((feats["or_high"].iloc[-1] + feats["or_low"].iloc[-1]) / 2),
    }
    out["report"] = bundle["report"]
    return out


# ============================================================
# Training in the background (first run, then daily after the close)
# ============================================================

STATUS = {}          # symbol -> {"state": "training"|"ready"|"error", "message": ...}
_LOCK = threading.Lock()


def needs_training(symbol, now=None):
    path = MODEL_DIR / f"{symbol}.joblib"
    if not path.exists():
        return True
    now = now or datetime.now()
    # Retraining reads a year of history (dozens of Groww calls): with a model already in place,
    # never do it while the market is open, so it can't eat into the live data limits.
    if now.weekday() < 5 and (9, 0) <= (now.hour, now.minute) < (15, 35):
        return False
    try:   # trained before the other-index / VIX inputs existed -> retrain (after the close)
        if "inputs" not in json.loads((MODEL_DIR / f"{symbol}_report.json").read_text()):
            return True
    except (OSError, ValueError):
        return True
    trained = datetime.fromtimestamp(path.stat().st_mtime)
    last_close = now.replace(hour=15, minute=35, second=0, microsecond=0)
    if now < last_close:
        last_close -= timedelta(days=1)
    while last_close.weekday() >= 5:
        last_close -= timedelta(days=1)
    return trained < last_close


HIST_DIR = Path(__file__).resolve().parent / "history"
HISTORY_START = datetime(2020, 1, 1)     # Groww serves index candles back to about 2020


def stored_history(provider, key, minutes):
    """
    Candles since 2020 kept on disk (history/<key>_<minutes>m.csv.gz). The first run downloads
    everything Groww has (a few minutes, after the close); later runs fetch only the new days.
    """
    HIST_DIR.mkdir(exist_ok=True)
    path = HIST_DIR / f"{key}_{minutes}m.csv.gz"
    old = None
    if path.exists():
        try:
            old = pd.read_csv(path, parse_dates=["timestamp"])
        except Exception:
            old = None
    if old is not None and len(old):
        days = max(2, (datetime.now() - old["timestamp"].max().to_pydatetime()).days + 2)
    else:
        days = (datetime.now() - HISTORY_START).days
    new = provider.get_training_history(key, minutes, days)
    parts = [d for d in (old, new) if d is not None and len(d)]
    if not parts:
        return new
    df = pd.concat(parts, ignore_index=True)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df.drop_duplicates("timestamp", keep="last").sort_values("timestamp").reset_index(drop=True)
    df.to_csv(path, index=False)
    return df


def train_symbol(provider, symbol):
    STATUS[symbol] = {"state": "training", "message": "Fetching history and training (first time up to ~10 minutes, then 2-4)...",
                      "since": time.time()}
    try:
        df5 = stored_history(provider, symbol, 5)
        try:
            daily = stored_history(provider, symbol, 1440)
        except Exception:
            daily = None
        bundle, report = train(symbol, df5, daily, fetch_extra(provider, symbol, stored=True))
        save(symbol, bundle)
        STATUS[symbol] = {"state": "ready", "message": f"Trained on {report['days']} days.", "since": time.time()}
    except ModuleNotFoundError as exc:
        STATUS[symbol] = {"state": "error", "since": time.time(),
                          "message": f"{exc.name} isn't installed. In the terminal run: pip install -r requirements.txt, "
                                     "then restart the dashboard."}
    except Exception as exc:
        STATUS[symbol] = {"state": "error", "message": str(exc)[:300], "since": time.time()}


def fetch_extra(provider, symbol, stored=False):
    """The other index and India VIX, 5-minute candles. Missing ones are simply left out."""
    out = {}
    for name, key in (("other", OTHER.get(symbol)), ("vix", "INDIAVIX")):
        if not key:
            continue
        try:
            df = stored_history(provider, key, 5) if stored else provider.get_recent_5m(key)
            if df is not None and len(df):
                out[name] = df
        except Exception:
            pass
    return out


def ensure_trained(provider, symbols, real=True):
    """Start background training for any index whose model is missing or older than the last close."""
    if not real:
        return
    with _LOCK:
        todo = [s for s in symbols if needs_training(s) and STATUS.get(s, {}).get("state") != "training"
                and not (STATUS.get(s, {}).get("state") == "error" and time.time() - STATUS[s]["since"] < 1800)]
        if not todo:
            return
        for s in todo:
            STATUS[s] = {"state": "training", "message": "Queued...", "since": time.time()}

    def run():
        for s in todo:
            train_symbol(provider, s)

    threading.Thread(target=run, daemon=True).start()


if __name__ == "__main__":
    # Train now from the command line:  python forecast.py
    from data_provider import get_provider
    prov = get_provider()
    import sys
    force = "--force" in sys.argv
    for sym in config.SYMBOLS:
        if not force and not needs_training(sym):
            print(f"{sym}: already trained after the last close (the dashboard did it), skipping. "
                  "Use python forecast.py --force to retrain anyway.")
            continue
        print(f"Training {sym}...")
        train_symbol(prov, sym)
        print(STATUS[sym])
        rep = MODEL_DIR / f"{sym}_report.json"
        if rep.exists():
            print(rep.read_text())


# ============================================================
# Live track record: every forecast is logged and scored later
# ============================================================

LOG = Path(__file__).resolve().parent / "forecast_log.csv"
LOG_FIELDS = ["asof", "symbol", "spot", "p_up_15", "p_up_30", "q50", "out_15", "out_30"]


def _read_log():
    if not LOG.exists():
        return pd.DataFrame(columns=LOG_FIELDS)
    try:
        # out_15 / out_30 hold 1, 0, "skip" or blank: read them as text so writing "skip" is fine
        return pd.read_csv(LOG, dtype={"out_15": object, "out_30": object})
    except Exception:
        return pd.DataFrame(columns=LOG_FIELDS)


def log_forecast(symbol, fc):
    """One row per symbol per 5-minute candle (repeat refreshes are ignored)."""
    if not fc:
        return
    log = _read_log()
    if ((log["asof"] == fc["asof"]) & (log["symbol"] == symbol)).any():
        return
    row = {"asof": fc["asof"], "symbol": symbol, "spot": round(fc["spot"], 2),
           "p_up_15": round(fc.get("raw_up_15", fc["up_15"]), 4),
           "p_up_30": round(fc.get("raw_up_30", fc["up_30"]), 4), "q50": round(fc["q50"], 2),
           "out_15": "", "out_30": ""}
    pd.concat([log, pd.DataFrame([row])], ignore_index=True).to_csv(LOG, index=False)


def score_log(symbol, one_min):
    """Fill in what happened 15 / 30 minutes after each logged forecast (1 = higher, 0 = not)."""
    if one_min is None or not len(one_min) or not LOG.exists():
        return
    log = _read_log()
    if log.empty:
        return
    m = one_min.copy()
    m["timestamp"] = pd.to_datetime(m["timestamp"])
    closes = m.set_index("timestamp")["close"]
    changed = False
    for i, r in log[log["symbol"] == symbol].iterrows():
        t0 = pd.Timestamp(r["asof"])
        for h in ("15", "30"):
            col = f"out_{h}"
            if str(r[col]) not in ("", "nan"):
                continue
            target = t0 + pd.Timedelta(minutes=int(h))
            if target.time() > pd.Timestamp("15:30").time():
                log.at[i, col] = "skip"
                changed = True
                continue
            # close of the 1-minute candle ending at the target time
            at = closes[(closes.index >= target - pd.Timedelta(minutes=1)) & (closes.index < target)]
            if len(at):
                log.at[i, col] = int(float(at.iloc[-1]) > float(r["spot"]))
                changed = True
    if changed:
        log.to_csv(LOG, index=False)


def live_record(symbol, horizon="30", threshold=None):
    """Live accuracy of logged forecasts: overall and when confident."""
    log = _read_log()
    log = log[(log["symbol"] == symbol) & (~log[f"out_{horizon}"].astype(str).isin(["", "nan", "skip"]))]
    if log.empty:
        return None
    p = log[f"p_up_{horizon}"].astype(float).to_numpy()
    y = log[f"out_{horizon}"].astype(float).to_numpy()
    out = {"n": int(len(y)), "hit": round(float(((p >= 0.5) == (y == 1)).mean()), 3),
           "since": str(log["asof"].iloc[0])[:10]}
    if threshold:
        sure = (p >= threshold) | (p <= 1 - threshold)
        if sure.any():
            out["n_confident"] = int(sure.sum())
            out["hit_confident"] = round(float(((p[sure] >= 0.5) == (y[sure] == 1)).mean()), 3)
    return out


# ============================================================
# Self-correcting confidence: the live track record tunes how sure the forecast says it is
# ============================================================

LIVE_MIN_SCORED = 150      # about 2 weeks of 5-minute forecasts for one index
LIVE_MIN_DAYS = 8
LIVE_WINDOW_DAYS = 30      # judge on the last month only


def live_correction(symbol, horizon):
    """
    How much of the model's lean survived live trading: 1.0 = its percentages matched what
    happened, 0.5 = it was only half as sure as it claimed should have been, 0 = no live edge.
    None until there are enough scored forecasts (then the model's own numbers are shown).
    """
    log = _read_log()
    col = f"out_{horizon}"
    log = log[(log["symbol"] == symbol) & (~log[col].astype(str).isin(["", "nan", "skip"]))]
    if log.empty:
        return None
    t = pd.to_datetime(log["asof"])
    log = log[t >= t.max() - pd.Timedelta(days=LIVE_WINDOW_DAYS)]
    if len(log) < LIVE_MIN_SCORED or pd.to_datetime(log["asof"]).dt.date.nunique() < LIVE_MIN_DAYS:
        return None
    p = log[f"p_up_{horizon}"].astype(float).to_numpy()
    y = log[col].astype(float).to_numpy()
    lean = np.sign(p - 0.5)
    claimed = np.abs(p - 0.5).mean()                 # how far from 50/50 it said it was, on average
    got = (lean * (y - 0.5)).mean()                  # how far from 50/50 it actually was, in its direction
    if claimed <= 0:
        return None
    return {"factor": round(float(np.clip(got / claimed, 0.0, 1.0)), 2), "n": int(len(y))}


def apply_live_correction(symbol, fc):
    """Pull the percentages toward 50% by the live factor. Keeps the raw numbers for the log."""
    if not fc:
        return fc
    for h in ("15", "30"):
        k = f"up_{h}"
        fc[f"raw_{k}"] = fc[k]
        corr = live_correction(symbol, h)
        if corr:
            fc[k] = 0.5 + corr["factor"] * (fc[k] - 0.5)
            fc.setdefault("live_correction", {})[h] = corr
    return fc
