"""
Groww's instrument list (every tradable contract: NSE / BSE stocks and F&O, MCX commodities),
downloaded once a day through the SDK and kept in .cache/instruments.csv.

Used to find:
  - the current MCX futures contract of a commodity (CRUDEOIL, NATURALGAS, GOLD, SILVER) and its options
  - the list of stocks that have F&O (the Stocks section scans those), with their company names
"""

import time
from pathlib import Path

import pandas as pd

CACHE = Path(__file__).resolve().parent / ".cache" / "instruments.csv"
MAX_AGE_S = 20 * 3600
_MEM = {"at": 0.0, "df": None}


def _norm(df):
    df = df.copy()
    df.columns = [str(c).strip().lower() for c in df.columns]
    for c in ("exchange", "segment", "instrument_type", "trading_symbol", "groww_symbol", "underlying_symbol", "name"):
        if c in df.columns:
            df[c] = df[c].astype(str).str.strip()
    if "expiry_date" in df.columns:
        df["expiry_date"] = pd.to_datetime(df["expiry_date"], errors="coerce")
    for c in ("strike_price", "lot_size"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def load(provider):
    """The full instrument list as a DataFrame (lower-case columns), or None if Groww can't give it."""
    if _MEM["df"] is not None and time.time() - _MEM["at"] < MAX_AGE_S:
        return _MEM["df"]
    if CACHE.exists() and time.time() - CACHE.stat().st_mtime < MAX_AGE_S:
        try:
            df = _norm(pd.read_csv(CACHE, low_memory=False))
            _MEM.update(at=time.time(), df=df)
            return df
        except Exception:
            pass
    sdk = getattr(provider, "groww", None) or getattr(provider, "client", None) or getattr(provider, "api", None)
    df = None
    for name in ("get_all_instruments", "get_instruments"):
        fn = getattr(sdk, name, None)
        if fn:
            try:
                df = fn()
                break
            except Exception:
                df = None
    if df is None or not len(df):
        if CACHE.exists():                         # an older copy beats nothing
            df = pd.read_csv(CACHE, low_memory=False)
        else:
            return None
    else:
        CACHE.parent.mkdir(exist_ok=True)
        pd.DataFrame(df).to_csv(CACHE, index=False)
    df = _norm(pd.DataFrame(df))
    _MEM.update(at=time.time(), df=df)
    return df


def _upper(s):
    return s.astype(str).str.upper()


def mcx_contracts(df, underlying, today):
    """(future row, options DataFrame of that expiry month) for the nearest MCX futures contract."""
    if df is None or "exchange" not in df:
        return None, None
    d = df[_upper(df["exchange"]) == "MCX"]
    und = _upper(d["underlying_symbol"]) if "underlying_symbol" in d else _upper(d["trading_symbol"]).str.extract(r"^([A-Z]+)")[0]
    d = d[und == underlying.upper()]
    if "expiry_date" in d:
        d = d[d["expiry_date"] >= pd.Timestamp(today).normalize()]
    itype = _upper(d["instrument_type"]) if "instrument_type" in d else pd.Series("", index=d.index)
    fut = d[itype.str.startswith("FUT")].sort_values("expiry_date")
    if fut.empty:
        return None, None
    f = fut.iloc[0].to_dict()
    opts = d[itype.isin(["CE", "PE"])]
    if not opts.empty and "expiry_date" in opts:
        nearest = opts["expiry_date"].min()
        opts = opts[opts["expiry_date"] == nearest]
    return f, opts


def fno_stocks(df):
    """[(symbol, company name)] for stocks with NSE F&O (indices left out)."""
    if df is None or "exchange" not in df:
        return []
    d = df[(_upper(df["exchange"]) == "NSE") & (_upper(df.get("segment", pd.Series("", index=df.index))) == "FNO")]
    if "instrument_type" in d:
        d = d[_upper(d["instrument_type"]).str.startswith("FUT")]
    und = d["underlying_symbol"] if "underlying_symbol" in d else d["trading_symbol"].str.extract(r"^([A-Z&-]+?)\d")[0]
    syms = sorted({str(u).upper() for u in und.dropna() if str(u).strip()})
    idx = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX"}
    names = {}
    cash = df[(_upper(df["exchange"]) == "NSE") & (_upper(df.get("segment", pd.Series("", index=df.index))) == "CASH")]
    if "name" in cash:
        names = dict(zip(_upper(cash["trading_symbol"]), cash["name"]))
    return [(s, str(names.get(s) or s)) for s in syms if s not in idx]


def describe(df, trading_symbol):
    """{underlying, type ('FUT'/'CE'/'PE'/'EQ'), strike, expiry, lot} for one contract, from the instrument list."""
    if df is None or "trading_symbol" not in df:
        return {}
    d = df[_upper(df["trading_symbol"]) == str(trading_symbol).upper()]
    if not len(d):
        return {}
    r = d.iloc[0].to_dict()
    typ = str(r.get("instrument_type") or "").upper()
    und = str(r.get("underlying_symbol") or "").upper()
    if und in ("", "NAN"):
        und = str(trading_symbol).upper()
    return {"underlying": und, "type": "FUT" if typ.startswith("FUT") else typ or "EQ",
            "strike": r.get("strike_price"), "expiry": str(r.get("expiry_date") or "")[:10],
            "lot": r.get("lot_size"), "segment": str(r.get("segment") or "").upper(),
            "exchange": str(r.get("exchange") or "").upper()}


def stock_option(df, underlying, price, typ, today, min_sessions=3):
    """The contract to use for a stock trade: the strike nearest the price (CE or PE), in the nearest expiry
    that still has at least `min_sessions` trading sessions left (else the next one).
    {trading_symbol, strike, expiry (date), lot, sessions} or None."""
    if df is None or "underlying_symbol" not in df or not price:
        return None
    import decay
    d = df[(_upper(df["exchange"]) == "NSE") & (_upper(df.get("segment", pd.Series("", index=df.index))) == "FNO")
           & (_upper(df["underlying_symbol"]) == underlying.upper()) & (_upper(df["instrument_type"]) == typ)]
    if "expiry_date" in d:
        d = d[d["expiry_date"] >= pd.Timestamp(today).normalize()]
    if d.empty:
        return None
    skipped = False
    for exp in sorted(d["expiry_date"].dropna().unique()):
        e = pd.Timestamp(exp).date()
        left = decay.sessions_left(today, e)
        if left < min_sessions:
            skipped = True
        if left >= min_sessions or exp == sorted(d["expiry_date"].dropna().unique())[-1]:
            o = d[d["expiry_date"] == exp].copy()
            o["dist"] = (o["strike_price"].astype(float) - float(price)).abs()
            r = o.sort_values("dist").iloc[0]
            chain = [(x["trading_symbol"], float(x["strike_price"])) for _, x in o.sort_values("strike_price").iterrows()]
            return {"trading_symbol": r["trading_symbol"], "strike": float(r["strike_price"]), "expiry": e,
                    "lot": int(float(r.get("lot_size") or 0)) or None, "sessions": left, "chain": chain,
                    "skipped_near": skipped}
    return None
