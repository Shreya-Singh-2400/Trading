"""Groww's live price stream (GrowwFeed): prices pushed as they change, instead of asking Groww every few seconds.

Used for the contracts you hold (F&O, MCX, stocks) and the NIFTY / BANKNIFTY index value, so the position cards
can update about every second without extra Groww calls. Everything falls back to the normal price read when
the stream isn't up (no connection, an SDK without GrowwFeed, outside market hours, mock data).

    live_feed.start(client)                 # once, with the GrowwAPI client (in the background)
    live_feed.want("NSE", "FNO", symbols)   # subscribe (new ones only), from the instrument list's exchange_token
    live_feed.price("NSE", "FNO", symbol)   # last price, or None when the stream can't be trusted for it
"""
import logging
import threading
import time

_S = {
    "client": None, "feed": None, "ok": False, "err": None, "tried": 0.0, "last_msg": 0.0,
    "tok": {},          # (exchange, segment, symbol) -> exchange_token
    "sym": {},          # (exchange, segment, exchange_token) -> symbol
    "subs": set(),      # (exchange, segment, symbol, kind)
    "cache": (0.0, {}, {}),   # (built at, ltp dict, index dict) parsed from the feed
}
_LOCK = threading.Lock()
RETRY_S = 60          # after a failed start (or a dropped stream), try again this much later
MAX_RESTARTS = 8      # a day; past this, stay on the normal price reads (the stream keeps failing)
STALE_S = 20          # no message at all for this long while subscribed: treat the stream as down
INDEX_TOKENS = {"NIFTY": "NIFTY", "BANKNIFTY": "BANKNIFTY", "FINNIFTY": "FINNIFTY", "MIDCPNIFTY": "MIDCPNIFTY"}


def _on_data(meta=None):
    _S["last_msg"] = time.time()


class _Quiet(logging.Handler):
    """The SDK logs every drop ("Disconnected", "Error: nats: unexpected EOF") and, with the old connection
    details, retries them every couple of seconds, filling the dashboard's window. Keep them out of the window
    and only note them here; a dropped stream is restarted with a fresh connection (see _check)."""
    def emit(self, record):
        msg = record.getMessage()
        if "Reconnected" in msg:
            _S["dropped"] = 0.0
        elif "Disconnected" in msg or "Error" in msg or "closed" in msg.lower():
            if not _S.get("dropped"):
                _S["dropped"] = time.time()
            _S["err"] = "Groww's stream dropped"


def _quiet_sdk():
    for name in ("growwapi.groww.nats_client", "growwapi.groww.feed", "nats", "nats.aio.client"):
        lg = logging.getLogger(name)
        if not any(isinstance(h, _Quiet) for h in lg.handlers):
            lg.addHandler(_Quiet())
        lg.propagate = False
        lg.setLevel(logging.INFO)


def _check():
    """A stream that dropped (and didn't come back within STALE_S) or went quiet: mark it down, so prices
    are read normally, and let start() open a fresh one (new socket token) after RETRY_S."""
    if not _S["ok"]:
        return
    dropped = _S.get("dropped") or 0
    quiet = _S["subs"] and time.time() - _S["last_msg"] > STALE_S
    if (dropped and time.time() - dropped > STALE_S) or quiet:
        with _LOCK:
            _S.update(ok=False, feed=None, subs=set(), dropped=0.0, tried=time.time(),
                      err=_S.get("err") or "Groww's stream went quiet")


def start(client):
    """Open the stream in the background (no-op if it's up or a recent attempt failed)."""
    _check()
    if client is None or _S["ok"] or time.time() - _S["tried"] < RETRY_S:
        return
    if _S.get("starts", 0) >= MAX_RESTARTS:
        return
    _S["tried"] = time.time()
    _S["starts"] = _S.get("starts", 0) + 1
    _S["client"] = client
    _quiet_sdk()

    def run():
        try:
            from growwapi import GrowwFeed
            feed = GrowwFeed(client)
            with _LOCK:
                _S.update(feed=feed, ok=True, err=None, subs=set(), last_msg=time.time())
        except Exception as exc:     # SDK without the feed, no connection, token refused...
            with _LOCK:
                _S.update(feed=None, ok=False, err=str(exc)[:160])
    threading.Thread(target=run, daemon=True, name="groww-feed").start()


def status():
    """'live' / 'off (reason)' for the page."""
    if alive():
        return "live"
    return "off" + (f" ({_S['err']})" if _S.get("err") else "")


def alive():
    _check()
    if not _S["ok"] or _S["feed"] is None:
        return False
    if _S.get("dropped"):
        return False          # dropped: read prices normally until it's back (or restarted)
    if _S["subs"] and time.time() - _S["last_msg"] > STALE_S:
        return False
    return True


def _token(exchange, segment, symbol, kind):
    key = (exchange, segment, symbol)
    if key in _S["tok"]:
        return _S["tok"][key]
    tok = None
    if kind == "index":
        tok = INDEX_TOKENS.get(symbol.upper(), symbol.upper())
    else:
        try:
            import instruments
            df = instruments.load(None)
            if df is not None and "exchange_token" in df and "trading_symbol" in df:
                d = df[df["trading_symbol"].astype(str).str.upper() == str(symbol).upper()]
                if "exchange" in d and len(d) > 1:
                    d = d[d["exchange"].astype(str).str.upper() == exchange]
                if len(d):
                    v = d.iloc[0]["exchange_token"]
                    tok = str(int(v)) if isinstance(v, float) and v == v else str(v)
        except Exception:
            tok = None
    if tok:
        _S["tok"][key] = tok
        _S["sym"][(exchange, segment, tok)] = symbol
    return tok


def want(exchange, segment, symbols, kind="ltp"):
    """Subscribe to these (new ones only). kind: 'ltp' for contracts / shares, 'index' for an index value."""
    if not alive():
        return
    new = []
    for s in symbols:
        if (exchange, segment, s, kind) in _S["subs"]:
            continue
        tok = _token(exchange, segment, s, kind)
        if tok:
            new.append((s, {"exchange": exchange, "segment": segment, "exchange_token": tok}))
    if not new:
        return
    try:
        fn = _S["feed"].subscribe_index_value if kind == "index" else _S["feed"].subscribe_ltp
        fn([i for _, i in new], on_data_received=_on_data)
        with _LOCK:
            _S["subs"].update((exchange, segment, s, kind) for s, _ in new)
    except Exception as exc:
        with _LOCK:
            _S.update(ok=False, err=str(exc)[:160])


def _parsed():
    """The feed's current prices, parsed at most every 0.3 s."""
    at, ltp, idx = _S["cache"]
    if time.time() - at < 0.3:
        return ltp, idx
    ltp, idx = {}, {}
    try:
        if any(k == "ltp" for *_, k in _S["subs"]):
            ltp = _S["feed"].get_ltp() or {}
        if any(k == "index" for *_, k in _S["subs"]):
            idx = _S["feed"].get_index_value() or {}
    except Exception:
        pass
    _S["cache"] = (time.time(), ltp, idx)
    return ltp, idx


def price(exchange, segment, symbol, kind="ltp"):
    """Last price from the stream, or None (not subscribed yet, no tick yet, or the stream is down)."""
    if not alive() or (exchange, segment, symbol, kind) not in _S["subs"]:
        return None
    tok = _S["tok"].get((exchange, segment, symbol))
    ltp, idx = _parsed()
    src = idx if kind == "index" else ltp
    d = (((src or {}).get(exchange) or {}).get(segment) or {}).get(tok)
    if not isinstance(d, dict):
        return None
    v = d.get("value") if kind == "index" else d.get("ltp")
    return float(v) if isinstance(v, (int, float)) and v > 0 else None
