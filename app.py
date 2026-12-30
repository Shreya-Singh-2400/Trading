"""
NIFTY / BANKNIFTY Market Intelligence Dashboard

    - CALL / PUT / NO-TRADE suggestion (rule-based, options_advisor.py)
    - Multi-timeframe technical analysis (1h / 15m / 5m)
    - Option-chain context (PCR, OI walls, suggested strike)
    - Signal log (how live signals turned out)
    - AI explanation of the already-computed analysis

The AI explains the deterministic analysis. It never generates the signal.

Run:  streamlit run app.py
"""

import hmac
from datetime import timedelta
import os
import threading
from pathlib import Path
import time

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

import alerts
import budget
import laptop_power
import config
import llm
import positions as positions_mod
import protection
import ui_theme as ui
from data_provider import get_provider, now_ist
from engine import run_live_analysis

load_dotenv()


# ============================================================
# PAGE
# ============================================================

st.set_page_config(
    page_title="Trading Agent",  # iPhone uses the first letter if no icon is found
    page_icon="static/apple-touch-icon.png",
    layout="wide",
    initial_sidebar_state="collapsed",   # open it with the » button at the top left
)

# Home-screen icon for "Add to Home Screen" on iPhone/Android. Streamlit has no
# setting for it, so a small script adds the <link> tags to the page head.
st.html(
    """
    <script>
    (() => {
        const doc = document;
        if (doc.querySelector('link[rel="apple-touch-icon"]')) return;
        const add = (tag, attrs) => {
            const el = doc.createElement(tag);
            Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
            doc.head.appendChild(el);
        };
        add("link", {rel: "apple-touch-icon", href: "app/static/apple-touch-icon.png"});
        add("link", {rel: "icon", type: "image/png", sizes: "180x180", href: "app/static/apple-touch-icon.png"});
        add("meta", {name: "apple-mobile-web-app-title", content: "Trading"});
    })();
    </script>
    """,
    unsafe_allow_javascript=True,
)

st.markdown(ui.CSS, unsafe_allow_html=True)


# ============================================================
# PASSWORD (set APP_PASSWORD in .env; required when opened from outside home)
# ============================================================

import timing
timing.install()      # slow web requests and Groww calls go to .cache/slow_<date>.log


@st.cache_resource
def _desktop_shortcut():
    """Once: a "Trading" shortcut on the Windows desktop with the T icon (static/trading.ico) that runs
    start_dashboard.bat. Done from here rather than in the .bat, which is being read while it updates."""
    if os.name != "nt":
        return
    here = Path(__file__).resolve().parent
    ps = ("$d=[Environment]::GetFolderPath('Desktop'); $l=Join-Path $d 'Trading.lnk'; "
          "if(-not (Test-Path $l)){ $s=(New-Object -ComObject WScript.Shell).CreateShortcut($l); "
          f"$s.TargetPath='{here / 'start_dashboard.bat'}'; $s.WorkingDirectory='{here}'; "
          f"$s.IconLocation='{here / 'static' / 'trading.ico'}'; $s.Description='Trading dashboard'; $s.Save() }}")
    try:
        import subprocess
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        pass


_desktop_shortcut()


@st.cache_resource
def _boot_id():
    """Different on every start of the dashboard (see ui.RELOAD_ON_RESTART)."""
    return f"{time.time():.0f}"


def require_password():
    expected = os.getenv("APP_PASSWORD", "").strip()
    if not expected or st.session_state.get("signed_in"):
        return

    # A tab left open across a restart reloads cleanly; and nothing from an earlier page shows under the card
    st.html(ui.RELOAD_ON_RESTART.replace("BOOT_ID", _boot_id()) +
            '<style>[data-stale="true"] { display: none !important; }</style>', unsafe_allow_javascript=True)
    # A narrow card in the middle of the page: a centre column, so it's centred whatever the page layout
    _, mid, _ = st.columns([1, 2.2, 1])
    box = mid.container(key="signin_box")
    box.markdown(ui.brand(config.DATA_MODE), unsafe_allow_html=True)

    locked_until = st.session_state.get("locked_until", 0)
    if time.time() < locked_until:
        box.error(f"Too many wrong tries. Try again in {int(locked_until - time.time())} seconds.")
        st.stop()

    with box:
        with st.form("sign_in"):
            entered = st.text_input("Password", type="password")
            ok = st.form_submit_button("Start Trading", width="stretch", icon=":material/trending_up:")

    if ok:
        if hmac.compare_digest(entered.encode(), expected.encode()):
            st.session_state["signed_in"] = True
            st.session_state.pop("failed_tries", None)
            st.rerun()
        tries = st.session_state.get("failed_tries", 0) + 1
        st.session_state["failed_tries"] = tries
        if tries >= 5:
            st.session_state["locked_until"] = time.time() + 60
            st.session_state["failed_tries"] = 0
        box.error("Wrong password.")
    st.stop()


require_password()


# ============================================================
# DATA PROVIDER (created once per session; Groww login happens here)
# ============================================================

def groww_shortcuts(where=st, heading=True):
    """Buttons that open the Groww pages needed for keys and the plan."""
    if heading:
        where.markdown("**Groww shortcuts**")
    for label, url in config.GROWW_LINKS.items():
        where.link_button(label, url, width="stretch")


@st.cache_resource(show_spinner="Connecting to data source...")
def load_provider(mode):
    return get_provider(mode)


try:
    provider = load_provider(config.DATA_MODE)
except Exception as exc:
    st.error(f"Could not start the {config.DATA_MODE} data provider: {exc}")
    st.info(
        "If login failed, open API keys, generate a new TOTP key and put the long token in "
        "GROWW_TOTP_KEY and the code under the QR in GROWW_TOTP_SECRET (.env), then restart. "
        "If it says Access forbidden, check your plan. "
        "To test without Groww, set DATA_MODE=dummy."
    )
    groww_shortcuts(heading=False)
    st.stop()

# Forecast model: train in the background if it's missing or older than the last close
try:
    import forecast as _fmod
    _fmod.ensure_trained(provider, list(config.SYMBOLS), real=provider.name != "dummy")
except Exception:
    pass


# ============================================================
# SIDEBAR (rarely needed: Groww shortcuts)
# ============================================================

with st.sidebar:
    st.markdown("**Live updates**")
    auto = st.toggle(
        f"Positions every {config.FAST_REFRESH_SECONDS}s, analysis every {config.AUTO_REFRESH_SECONDS}s",
        value=True,
        key="auto_refresh",
        help="Keep this on while trading: open positions get a fresh price, stop and exit check every few "
             "seconds (market hours), and the signals, forecast and charts re-read the market every minute. "
             "Turn it off only to pause, e.g. to read calmly or after the close.",
    )
    st.markdown("**Sound & notifications**")
    st.html(ui.ALERTS_PANEL, unsafe_allow_javascript=True)
    st.divider()

groww_shortcuts(st.sidebar)
st.sidebar.caption(
    "With TOTP login a fresh access token is made on every start, so you only need "
    "these pages if the plan lapses or you replace your key."
)


# ============================================================
# INDEX PICKER + REFRESH (in the page, so it works on a phone)
# ============================================================

st.markdown(ui.brand(provider.name), unsafe_allow_html=True)

def alerts_bell():
    """Bell in the top-right corner: today's alerts and orders sent from here (on every tab)."""
    log = st.session_state.get("alert_log") or []
    placed = st.session_state.get("orders_today") or []
    with st.container(key="alerts_bell"):
        with st.popover(f"{len(log)}" if log else "", icon=":material/notifications:",
                        help="Today's alerts and orders"):
            st.markdown(f"**Alerts today ({len(log)})**")
            if log:
                st.markdown('<div class="bell-list">' + "".join(
                    f"<p><b>{s_}</b> {ui.escape(m)}</p>" for s_, m in log) + "</div>", unsafe_allow_html=True)
            else:
                st.caption("None yet. Keep Live updates on (left pane) to get alerts for signal changes, stop-loss, target and losses.")
            if placed:
                st.markdown(f"**Orders sent from here ({len(placed)})**")
                st.markdown('<div class="bell-list">' + "".join(
                    f"<p><b>{s_}</b> {ui.escape(m)}</p>" for s_, m in placed) + "</div>", unsafe_allow_html=True)


# Sections, like Groww's tabs: index options, MCX commodities, F&O stocks
SECTIONS = ["Index F&O", "Commodities", "Stocks"]
if st.session_state.get("section") not in SECTIONS:
    st.session_state.pop("section", None)
section = st.segmented_control("Section", SECTIONS, default=SECTIONS[0], key="section",
                               label_visibility="collapsed", width="stretch") or SECTIONS[0]
if section != "Index F&O":
    import sections
    st.session_state.pop("index_pick", None)     # re-seeded from index_choice when Index F&O opens again
    st.markdown(ui.index_theme("COMMODITIES" if section == "Commodities" else "STOCKS") + ui.CSS_ONLY, unsafe_allow_html=True)
    st.html(ui.SCROLL_KEEP + ui.RELOAD_ON_RESTART.replace("BOOT_ID", _boot_id()), unsafe_allow_javascript=True)
    if provider.name == "dummy":
        st.info("Commodities and Stocks need live Groww data (DATA_MODE=groww).")
    elif section == "Commodities":
        sections.commodities_page(provider, now_ist(), bell=alerts_bell)
    else:
        sections.stocks_page(provider, now_ist(), bell=alerts_bell)
    st.stop()

with st.container(key="index_row"):
    pick = st.container()

    with pick:
        # The choice is remembered separately: the switch isn't drawn while Commodities / Stocks are open,
        # and Streamlit forgets an undrawn switch, which brought it back showing NIFTY with BANKNIFTY's data
        choices = list(config.SYMBOLS)
        remembered = st.session_state.get("index_choice")
        if remembered not in choices:
            remembered = choices[0]
        # The switch's value lives in session state (no default), set from the remembered choice whenever
        # Streamlit has dropped it, so the switch and the data always show the same index
        if st.session_state.get("index_pick") not in choices:
            st.session_state["index_pick"] = remembered
        symbol = st.segmented_control(
            "Index",
            choices,
            key="index_pick",
            label_visibility="collapsed",
            width="stretch",
        ) or remembered
        st.session_state["index_choice"] = symbol


# A different background per index, so it's obvious which one you're looking at. These only add styles
# and scripts, so they sit in a hidden box (each would otherwise add a gap above the "Updated" line)
# Styles and scripts only: each is marked CSS_ONLY and hidden, so they add no gaps. They stay separate
# elements in a fixed order (wrapping them in a box made the live section draw into the wrong places)
st.markdown(ui.index_theme(symbol) + ui.CSS_ONLY, unsafe_allow_html=True)
st.markdown(ui.INDEX_ONLY_CSS + ui.CSS_ONLY, unsafe_allow_html=True)
st.html(ui.ALERTS_UNLOCK, unsafe_allow_javascript=True)   # sound / notifications on at the first click
st.html(ui.SCROLL_KEEP + ui.RELOAD_ON_RESTART.replace("BOOT_ID", _boot_id()),
        unsafe_allow_javascript=True)      # tabs don't make the page jump; a reconnected old tab reloads
pause_box = st.container()   # always there, so the live sections below keep their place
if not auto:
    pause_box.warning("Live updates are paused: positions, stops and alerts aren't being checked. "
               "Turn them on under *Live updates* in the left pane.", icon=":material/pause_circle:")

# The forecast model has no tab of its own: its card sits above, its trade shows there when it clears the
# bar, and it is added to these reads as a reason ("model agrees") or a caution ("model disagrees").
STYLES = {"Scalp": "scalp", "Up to 30 min": "swing30", "BTST": "btst"}
DEFAULT_STYLE = "Up to 30 min"
cache_key = f"analysis_{symbol}"


@st.cache_resource
def _background():
    """Analysis results made in a background thread, shared by every open tab (laptop + phone)."""
    return {"results": {}, "errors": {}, "threads": {}, "lock": threading.Lock()}


def _refresh_in_background(sym):
    """Start one background analysis for `sym` unless one is already running."""
    bg = _background()
    with bg["lock"]:
        t = bg["threads"].get(sym)
        if t is not None and t.is_alive():
            return

        def work():
            try:
                t0 = time.time()
                res = run_live_analysis(provider, sym)
                timing.note(f"full read {sym}", time.time() - t0)
                bg["results"][sym] = (time.time(), res)
                bg["errors"].pop(sym, None)
                _save_snapshot(sym, res)
            except Exception as exc:   # shown on the page at the next re-run
                bg["errors"][sym] = (time.time(), exc)

        t = threading.Thread(target=work, name=f"analysis-{sym}", daemon=True)
        bg["threads"][sym] = t
        t.start()


def _show_refresh_error(exc):
    last = st.session_state[cache_key].get("asof")
    when = f" from {last:%H:%M}" if last is not None else ""
    text = str(exc)
    if any(k in text for k in ("NameResolutionError", "getaddrinfo", "Max retries exceeded",
                               "ConnectionError", "timed out", "Temporary failure in name resolution")):
        st.warning(f"No connection to Groww just now (the laptop's internet dropped for a moment). "
                   f"Showing the last read{when}; it tries again on its own.", icon=":material/wifi_off:")
    else:
        st.warning(f"Couldn't refresh just now; showing the last read{when}. Groww said: {text[:200]}")


SNAP_DIR = Path(__file__).resolve().parent / ".cache"


def _save_snapshot(sym, result):
    """The last full read, kept on disk so the next start can show it at once (background thread)."""
    def work():
        import pickle
        try:
            SNAP_DIR.mkdir(exist_ok=True)
            tmp = SNAP_DIR / f"last_read_{sym}.tmp"
            tmp.write_bytes(pickle.dumps({"saved": time.time(), "result": result}))
            tmp.replace(SNAP_DIR / f"last_read_{sym}.pkl")
        except Exception:
            pass
    threading.Thread(target=work, daemon=True).start()


def _load_snapshot(sym, max_age_h=72):
    import pickle
    try:
        d = pickle.loads((SNAP_DIR / f"last_read_{sym}.pkl").read_bytes())
        if time.time() - d["saved"] < max_age_h * 3600:
            return d["result"]
    except Exception:
        pass
    return None


def fetch(force=False):
    """
    The latest analysis, without making the page wait for Groww:
      - first load or the Refresh button: run it now
      - otherwise: show the last read straight away, and when it's older than the refresh
        interval start a new one in the background; it appears on the next quick re-run.
    Buttons and confirm boxes stay responsive while Groww is being read.
    """
    stamp_key = f"fetched_{symbol}"
    bg = _background()
    have = cache_key in st.session_state

    if have and not force:
        done = bg["results"].get(symbol)
        if done and done[0] > st.session_state.get(stamp_key, 0):
            result = done[1]                        # a background read finished: use it
        else:
            err = bg["errors"].get(symbol)
            if err and err[0] > st.session_state.get(stamp_key, 0):
                _show_refresh_error(err[1])
            if time.time() - st.session_state.get(stamp_key, 0) >= config.AUTO_REFRESH_SECONDS - 5:
                _refresh_in_background(symbol)
            return st.session_state[cache_key]
    else:
        warm = bg["results"].get(symbol)
        if not (force or have) and warm and time.time() - warm[0] < 300:
            # read in the background while the other index was on screen: use it straight away
            st.session_state[cache_key] = warm[1]
            st.session_state[stamp_key] = warm[0]
            return warm[1]
        snap = None if (force or have) else _load_snapshot(symbol)
        if snap is not None:
            # Opening: show the last saved read at once (its time is on the "Updated" line) and read
            # fresh data in the background; the refresh arc spins until it's in
            st.session_state[cache_key] = snap
            st.session_state[stamp_key] = 0
            _refresh_in_background(symbol)
            return snap
        try:
            t0 = time.time()
            with st.spinner("Reading the market from Groww…"):
                result = run_live_analysis(provider, symbol)
            timing.note(f"full read {symbol} (first)", time.time() - t0)
            bg["results"][symbol] = (time.time(), result)
            _save_snapshot(symbol, result)
        except Exception as exc:
            if have:   # keep showing the last good read
                _show_refresh_error(exc)
                return st.session_state[cache_key]
            st.error(f"Analysis failed: {exc}")
            if "forbidden" in str(exc).lower() or "login" in str(exc).lower():
                st.info("This usually means the Groww plan lapsed or the TOTP key changed.")
                groww_shortcuts(heading=False)
            st.stop()

    # Alerts: compare with the previous read of this index
    snap_key = f"snap_{symbol}"
    messages = alerts.changes(symbol, st.session_state.get(snap_key), alerts.snapshot(result),
                              positions=not _fast_on(result, provider.uses_real_clock and result["asof"].weekday() < 5
                                                     and config.MARKET_OPEN <= f"{result['asof']:%H:%M}" < config.FNO_CLOSE))
    st.session_state[snap_key] = alerts.snapshot(result)
    pnl_now = result.get("fno_pnl") or {}
    if messages and isinstance(pnl_now.get("total"), (int, float)) and pnl_now["total"] <= -config.DAILY_LOSS_LIMIT:
        # Past the daily loss limit: no "new signal / new setup" alerts (exits, stops and targets still come)
        messages = [m for m in messages if ": new " not in m]
    if messages:
        log = st.session_state.setdefault("alert_log", [])
        stamp = f"{result['asof']:%H:%M}"
        for m in messages:
            log.insert(0, (stamp, m))
        del log[20:]
        st.session_state["pending_alerts"] = messages

    st.session_state[cache_key] = result
    st.session_state[stamp_key] = (bg["results"].get(symbol) or (time.time(),))[0]
    st.session_state.pop(f"ai_{symbol}", None)
    return result



# ============================================================
# COST, BALANCE AND BUYING (two steps: Review, then Confirm)
# ============================================================

def orders_blocked_reason(market_open):
    if not config.ALLOW_ORDERS:
        return "Buying from here is off. Add ALLOW_ORDERS=1 to .env and restart to turn it on."
    if not os.getenv("APP_PASSWORD", "").strip():
        return "Set APP_PASSWORD in .env before buying from here (the page is reachable from your phone)."
    if config.DATA_MODE != "groww":
        return "Buying needs live Groww data (DATA_MODE=groww)."
    if not market_open:
        return "Market is closed, so buying is off."
    return None


def _fast_on(result, market_open):
    """The quick position loop: auto-refresh on, live data, market open. With no positions it only checks
    (every few seconds, Groww's order/position limit) for a new trade, so a fresh buy shows within seconds."""
    return bool(auto and market_open and config.DATA_MODE == "groww")


NEW_TRADE_CHECK_SECONDS = 4   # how often the 3-second loop asks Groww for your positions

@st.cache_data(ttl=0.8, show_spinner=False)
def _live_prices(option_symbols, index_key):
    """Shared by every open tab (laptop + phone), so two screens don't double the Groww calls."""
    return provider.get_live_prices(list(option_symbols), [index_key])


def _verdict_alert(p):
    """Alert when the verdict on a card changes (Hold / Book profit / Exit ...), from the same check the card shows."""
    if (p.get("quantity") or 0) <= 0:
        return
    shown = st.session_state.setdefault("shown_verdicts", {})
    sym = p["trading_symbol"]
    now, was = p.get("verdict"), shown.get(sym)
    shown[sym] = now
    if not was or was == now:
        return
    name = f"{p['strike']:.0f} {p['side']}" if p.get("strike") else sym
    note = (p.get("notes") or [""])[0]
    act = ui.short_exit(p["exit_text"]) if p.get("exit_text") else ""
    text = {
        "EXIT": (f"EXIT your {name}: {note} {act}".strip(), True),
        "BOOK_PROFIT": (f"BOOK PROFIT on your {name}: {act or note}", True),
        "TIGHTEN": (f"Your {name} is in profit with a pullback sign: {note}", False),
        "WATCH": (f"Caution on your {name}: {note}", False),
        "HOLD": (f"Your {name} is back to hold.", False),
        "MOSTLY_LOST": (f"Your {name} is mostly lost: exit or hold is your choice.", False),
    }.get(now)
    if text:
        _fast_alert(text[0], urgent=text[1], key=f"{sym}|verdict|{now}")


def _fast_alert(text, urgent=True, key=None):
    """Toast + sound + bell entry, once per key every 5 minutes."""
    seen = st.session_state.setdefault("fast_alerted", {})
    key = key or text
    if time.time() - seen.get(key, 0) < 300:
        return
    seen[key] = time.time()
    log = st.session_state.setdefault("alert_log", [])
    log.insert(0, (time.strftime("%H:%M:%S"), text))
    del log[20:]
    st.toast(text, icon=":material/notifications_active:", duration="long")
    st.html(ui.alert_script(text, urgent=urgent, nonce=time.time()), unsafe_allow_javascript=True)


def positions_with_exits(result, market_open):
    """Positions on their own quick loop: every few seconds while the market is open."""
    drafting = any(k.startswith(("sl_draft_", "exit_draft_", "add_draft_")) and v for k, v in st.session_state.items())
    import live_feed
    # Live price stream up: prices cost no Groww call, so the cards can check every second
    every = ((1 if live_feed.alive() else config.FAST_REFRESH_SECONDS)
             if _fast_on(result, market_open) and not drafting else None)

    @st.fragment(run_every=every)
    def _live():
        _positions_now(result, market_open, live=bool(every))
    _live()


@st.cache_data(ttl=NEW_TRADE_CHECK_SECONDS, show_spinner=False)
def _positions_raw(index_key):
    """
    Your positions from Groww (shared by every open tab; Groww's order/position limit, not the live-price
    one): this index's, plus every open F&O contract (SENSEX, the other index...) as [symbol, net qty].
    Used to spot a new trade or exit, on any index, within seconds.
    """
    rows = provider.get_positions(index_key)
    open_all = []
    for r in getattr(provider, "_last_rows", None) or []:
        try:
            if any(k in r for k in ("credit_quantity", "debit_quantity")):
                q = (float(r.get("credit_quantity") or 0) + float(r.get("carry_forward_credit_quantity") or 0)
                     - float(r.get("debit_quantity") or 0) - float(r.get("carry_forward_debit_quantity") or 0))
            else:
                q = float(r.get("quantity") or 0)
        except (TypeError, ValueError):
            continue
        if q:
            open_all.append((str(r.get("trading_symbol")), round(q)))
    return rows, sorted(open_all)


def _held(rows, avg_key):
    return sorted((str(r.get("trading_symbol")), round(float(r.get("quantity") or 0)), round(float(r.get(avg_key) or 0), 2))
                  for r in rows or [] if float(r.get("quantity") or 0) != 0)


def _pick_up_new_trades(result):
    """A trade or exit made since the last full read (on any index): update the cards and the P&L now."""
    try:
        raw, open_all = _positions_raw(symbol)
    except Exception:
        return
    if raw is None:
        return
    mine_changed = _held(raw, "net_price") != _held(result.get("positions"), "avg_price")
    shown = sorted((str(r[0]), round(float(r[1]))) for r in ((result.get("fno_pnl") or {}).get("open_rows") or []))
    others_changed = open_all != shown
    if not (mine_changed or others_changed):
        return
    try:
        if mine_changed:
            result["positions"] = positions_mod.analyse_positions(
                raw, symbol, result, [result.get("chain"), result.get("next_chain")], quote_fn=provider.get_option_ltp)
            result["positions_error"] = None
            positions_mod.back_with_setups(result["positions"], result.get("setups"))
        pnl = provider.fno_pnl_today()          # from the same positions read, so the P&L box matches at once
        if pnl:
            result["fno_pnl"] = pnl
    except Exception:
        pass


def _positions_now(result, market_open, live):
    """Each position card with its own Exit / stop-loss buttons inside it."""
    if live and config.SHOW_POSITIONS:
        _pick_up_new_trades(result)
    # Mostly-lost positions ("Your choice") go last, so the ones that still need decisions come first
    positions = sorted(result.get("positions") or [], key=lambda p: p.get("verdict") == "MOSTLY_LOST")
    error = result.get("positions_error")
    blocked = orders_blocked_reason(market_open)

    pnl = dict(result.get("fno_pnl") or {}) or None
    prices = {}
    if live and ((positions and not error) or (pnl and pnl.get("open_rows"))):
        held = tuple(sorted({p["trading_symbol"] for p in positions if (p.get("quantity") or 0) != 0}
                            | {r[0] for r in (pnl or {}).get("open_rows") or []}))
        try:
            prices = _live_prices(held, symbol)
        except Exception:
            prices = {}
        # Today's F&O P&L, live: booked stays, open lots at the fresh prices (same price call)
        if pnl and pnl.get("open_rows"):
            opts = prices.get("options") or {}
            fresh = [(opts.get(sym), q, a) for sym, q, a in pnl["open_rows"]]
            if all(isinstance(px, (int, float)) for px, _, _ in fresh):
                pnl["open"] = round(sum((px - a) * q for px, q, a in fresh), 2)
                pnl["total"] = round(pnl["realised"] + pnl["open"], 2)
                pnl["live_at"] = time.strftime("%H:%M:%S")
    st.markdown(ui.fno_pnl_strip(pnl), unsafe_allow_html=True)
    # always drawn (empty when not needed), so nothing below shifts place
    st.markdown(ui.LOSS_LIMIT_CSS + ui.loss_limit_banner(pnl, config.DAILY_LOSS_LIMIT), unsafe_allow_html=True)
    if provider.name != "dummy" and config.SHOW_POSITIONS:
        import sections
        sections.portfolio_box(provider)
    # Open F&O positions on other underlyings (SENSEX, the other index, ...): shown below this
    # index's positions, managed in Groww
    others_html = ""
    others = []
    if pnl and pnl.get("open_rows"):
        mine = {p["trading_symbol"] for p in positions}
        opts = prices.get("options") or {}
        others = [(sym, q, a, opts.get(sym) or (pnl.get("open_ltp") or {}).get(sym))
                  for sym, q, a in pnl["open_rows"] if sym not in mine]
    # MCX positions (gold, crude, ...) too: Groww keeps them in a separate segment, read in the background
    if provider.name != "dummy":
        import my_positions
        import sections
        mcx = sections._bg("mypos_commodities", lambda: my_positions.read(provider, "commodities", now_ist()), max_age=10) or {}
        for mp in mcx.get("positions") or []:
            nm = (f'{mp["underlying"]} {float(mp.get("strike") or 0):g} {mp["type"]}' if mp.get("type") in ("CE", "PE")
                  else f'{mp["underlying"]} FUT') + " (MCX)"
            others.append((mp["trading_symbol"], mp["quantity"], mp["avg"], mp.get("ltp"), nm))
    if others:
        others_html = ui.other_positions(others, symbol)

    if live and positions and not error:
        spot = (prices.get("index") or {}).get(symbol)
        fresh = []
        for p in positions:
            q, hit = positions_mod.refresh_live(p, (prices.get("options") or {}).get(p["trading_symbol"]),
                                                spot, symbol, time.strftime("%H:%M"), result=result)
            fresh.append(q)
            if hit:
                _fast_alert(hit, key=f"{p['trading_symbol']}|{hit.split(':')[0]}")
            else:
                _verdict_alert(q)
        positions = fresh
        st.session_state[f"live_at_{symbol}"] = time.strftime("%H:%M:%S")

    if not blocked and not error:
        keep_protections(positions)

    if error or not positions:
        st.markdown(ui.positions_cards(symbol, positions, error) or
                    f'<div class="empty-note">No open {symbol} positions. When you buy one, it shows here with its '
                    "stop-loss, target and exit buttons, checked every few seconds.</div>", unsafe_allow_html=True)
        if others_html:
            st.markdown(others_html, unsafe_allow_html=True)
        return
    longs = {p["trading_symbol"] for p in positions if (p.get("quantity") or 0) > 0}
    try:    # stop-losses placed in the Groww app (TSL / SL / GTT), not from here
        external = provider.external_stops() if longs and hasattr(provider, "external_stops") else {}
    except Exception:
        external = {}
    now_hm = (now_ist().hour, now_ist().minute)
    lot = config.SYMBOLS[symbol].get("lot_size", 1)
    for p in positions:
        if p["trading_symbol"] in longs:
            p["protection"] = protection.get(p["trading_symbol"]) or external.get(p["trading_symbol"])
            p["prot_suggest"] = protection.suggest(p)
            p["add"] = positions_mod.add_lot_suggestion(p, result, lot, result.get("balance"), now_hm) if market_open else None
    title = "Your open positions"
    if live:
        import live_feed
        title += (f' <span class="live-tag">● live · {st.session_state.get(f"live_at_{symbol}", "")}'
                  + (" · streaming" if live_feed.alive() else "") + "</span>")
    st.markdown(f'<div class="section-title">{title}</div>', unsafe_allow_html=True)
    details = {}
    for p, card in ui.positions_cards(symbol, positions, as_list=True, exit_room=longs, details_out=details):
        st.markdown(card, unsafe_allow_html=True)
        if p["trading_symbol"] in longs:
            row = st.container(horizontal=True, horizontal_alignment="right", key=f"posbtns_{p['trading_symbol']}",
                               gap="small")
            with row:
                with st.popover("", icon=":material/info:", key=f"posinfo_{p['trading_symbol']}", width="stretch",
                                help="Details: odds of holding, best price so far, premium stop and the reasons"):
                    st.markdown(details.get(p["trading_symbol"], ""), unsafe_allow_html=True)
            add_controls(p, blocked, row)
            exit_controls(p, blocked, row)
            stoploss_controls(p, blocked, row)
        elif details.get(p["trading_symbol"]):
            with st.expander("Details"):
                st.markdown(details[p["trading_symbol"]], unsafe_allow_html=True)
    if positions:
        import stop_review
        st.caption(stop_review.line())
    if blocked:
        st.caption(blocked.replace("buying", "exiting and stop-loss orders").replace("Buying", "Exiting"))
    if others_html:
        st.markdown(others_html, unsafe_allow_html=True)


def keep_protections(positions):
    """
    Look after stop-loss orders already at Groww:
      - filled or cancelled there -> forget it and tell you
      - position closed -> cancel the leftover order, so it can't open a short later
      - trailing on and the trailing stop rose -> move the order up (never down)
    """
    active = protection.all_active()
    if not active:
        return
    held = {p["trading_symbol"]: p for p in positions}
    checked = st.session_state.setdefault("prot_checked", {})
    for sym, prot in active.items():
        if sym not in held and not sym.startswith(config.SYMBOLS[symbol]["trading_symbol"]):
            continue   # belongs to the other index; its page looks after it
        p = held.get(sym)
        name = f"{p['strike']:.0f} {p['side']}" if p and p.get("strike") else sym
        # 1. Status at Groww, every 15 s
        if time.time() - checked.get(sym, 0) >= 15:
            checked[sym] = time.time()
            status = str(provider.protection_status(prot) or "").upper()
            if status in protection.DONE:
                protection.forget(sym)
                filled = status in ("TRIGGERED", "COMPLETED", "EXECUTED")
                _fast_alert(f"{'EXIT' if filled else 'Note'}: Groww {'filled' if filled else status.lower()} the "
                            f"stop-loss order on {name} (stop ₹{prot['stop']:,.2f}).", urgent=filled, key=f"done|{sym}")
                continue
        # 2. Position gone (seen missing twice, 20 s apart, so one empty reply can't strip the stop) -> cancel it
        missing = st.session_state.setdefault("prot_missing", {})
        if p is None or (p.get("quantity") or 0) <= 0:
            first = missing.setdefault(sym, time.time())
            if time.time() - first < 20:
                continue
            missing.pop(sym, None)
            try:
                provider.cancel_protection(prot)
                protection.forget(sym)
                _fast_alert(f"Cancelled the Groww stop-loss on {name}: the position is closed.", urgent=False,
                            key=f"gone|{sym}")
            except Exception as exc:
                _fast_alert(f"Couldn't cancel the leftover stop-loss on {name} ({exc}). Cancel it in the Groww app.",
                            key=f"gonefail|{sym}")
            continue
        missing.pop(sym, None)
        if prot.get("quantity", 0) > p["quantity"]:
            _fast_alert(f"Check {name}: the Groww stop-loss is for {prot['quantity']} but you now hold "
                        f"{p['quantity']:.0f}. Cancel it and place it again for the right quantity.", key=f"qty|{sym}")
            continue
        # 3. Trail it up
        sug = protection.suggest(p)
        moved = st.session_state.setdefault("prot_moved", {})
        if sug and protection.needs_move(prot, sug["stop"]) and time.time() - moved.get(sym, 0) >= 20:
            moved[sym] = time.time()
            try:
                new = provider.move_protection(sym, prot, sug["stop"], protection.reference("TR"))
                protection.remember(sym, new, trailing=True)
                _fast_alert(f"Moved the Groww stop-loss on {name} up from ₹{prot['stop']:,.2f} to "
                            f"₹{new['stop']:,.2f} ({sug['why']}).", urgent=False, key=f"move|{sym}|{new['stop']}")
            except Exception as exc:
                _fast_alert(f"Couldn't move the stop-loss on {name} ({exc}). It is still at ₹{prot['stop']:,.2f}; "
                            "check it in the Groww app.", key=f"movefail|{sym}")


def stoploss_controls(p, blocked, row):
    """'Place stop-loss at ₹X' -> confirm (price, target, trailing) -> one order at Groww. Or cancel the one there."""
    sym = p["trading_symbol"]
    prot, sug = p.get("protection"), p.get("prot_suggest")
    key = f"sl_draft_{sym}"
    draft = st.session_state.get(key)

    with row:
        if prot and prot.get("external"):
            st.button(f"SL ₹{prot['stop']:,.2f} in Groww", key=f"sl_ext_{sym}", disabled=True, width="stretch",
                      icon=":material/verified_user:",
                      help="Placed in the Groww app. Change or cancel it there; this page only shows it.")
            return
        if prot:
            trailing = st.toggle("Trail SL", value=bool(prot.get("trailing")), key=f"sl_trail_{sym}",
                                 help="Moves the stop-loss at Groww up (never down) as the trailing stop rises.")
            if trailing != bool(prot.get("trailing")):
                protection.set_trailing(sym, trailing)
            if st.button("Cancel SL", key=f"sl_cancel_{sym}", disabled=bool(blocked), width="stretch",
                         icon=":material/remove_moderator:"):
                try:
                    provider.cancel_protection(prot)
                    protection.forget(sym)
                    st.toast("Stop-loss at Groww cancelled.", icon=":material/check_circle:")
                except Exception as exc:
                    st.error(f"Couldn't cancel: {exc}. Cancel it in the Groww app.")
                st.rerun(scope="fragment")
            return
        if not sug or not sug.get("stop"):
            return
        if st.button(f"SL ₹{sug['stop']:,.2f}", key=f"sl_{sym}", disabled=bool(blocked) or bool(draft), width="stretch",
                     icon=":material/shield:", help="An order that sits at Groww and sells this position if the "
                     "premium falls to the stop, even if this dashboard or laptop is off."):
            st.session_state[key] = {"stop": sug["stop"], "target": sug.get("target"), "why": sug["why"],
                                     "created": time.time()}
            st.rerun()   # whole page, so the 3-second loop pauses while you confirm

    if not draft:
        return
    nrml = str(p.get("product") or "").upper() == "NRML"
    with st.container(border=True):
        st.markdown(f"**Confirm: stop-loss at Groww for {p['quantity']:.0f} qty of {sym}** ({p.get('product')})")
        st.caption(f"Suggested from the {draft['why']}. Live price ₹{p.get('ltp') or 0:,.2f}.")
        stop = st.number_input("Sell if the premium falls to (₹)", min_value=0.05,
                               max_value=float(max((p.get("ltp") or 1) - 0.05, 0.05)),
                               value=float(min(draft["stop"], max((p.get("ltp") or 1) - 0.05, 0.05))),
                               step=0.05, format="%.2f", key=f"sl_stop_{sym}")
        target = None
        if nrml:
            tdef = float(draft.get("target") or round((p.get("ltp") or 0) * 1.5, 1))
            target = st.number_input("…or book profit at (₹), whichever comes first", min_value=float(p.get("ltp") or 0) + 0.05,
                                     value=max(tdef, float(p.get("ltp") or 0) + 0.05), step=0.05, format="%.2f",
                                     key=f"sl_tgt_{sym}")
            st.caption("NRML: placed as one OCO order at Groww (stop-loss + target; one filling cancels the other).")
        else:
            st.caption("MIS: placed as a SELL stop-loss-market order at Groww (Groww's F&O OCO needs NRML). "
                       "Intraday orders end with the day.")
        trailing = st.checkbox("Keep it trailing: move it up (never down) as the trailing stop rises", value=True,
                               key=f"sl_trailing_{sym}")
        avg = p.get("avg_price") or 0
        loss = (stop - avg) * p["quantity"] if avg else None
        if loss is not None:
            st.markdown(f"If it fills at ₹{stop:,.2f}: about **{'+' if loss >= 0 else '−'}₹{abs(loss):,.0f}** before charges "
                        "(a stop-loss-market fill can be a little lower in a fast fall).")
        stale = time.time() - draft["created"] > 60
        if stale:
            st.warning("This is over a minute old. Cancel and press the button again.")
        c1, c2 = st.columns(2)
        confirm = c1.button("Place stop-loss", type="primary", width="stretch", disabled=stale or bool(blocked),
                            key=f"sl_confirm_{sym}")
        if c2.button("Cancel", width="stretch", key=f"sl_back_{sym}"):
            st.session_state.pop(key, None)
            st.rerun()

    if confirm:
        st.session_state.pop(key, None)   # one click = at most one order
        try:
            prot = provider.protect_position(sym, int(p["quantity"]), p.get("product"), stop, target,
                                             protection.reference())
        except Exception as exc:
            st.error(f"Stop-loss not placed: {exc}")
            return
        if not prot.get("id"):
            st.error(f"Groww didn't return an order id ({prot}). Check the Groww app before trying again.")
            return
        protection.remember(sym, prot, trailing)
        msg = (f"Stop-loss placed at Groww: {sym} {prot['kind']} stop ₹{prot['stop']:,.2f}"
               + (f", target ₹{prot['target']:,.2f}" if prot.get("target") else "") + f" (id {prot['id']}).")
        st.session_state.setdefault("orders_today", []).insert(0, (time.strftime("%H:%M"), msg))
        st.toast(msg, icon=":material/shield:", duration="long")
        st.rerun(scope="fragment")


def add_controls(p, blocked, row):
    """'Add 1 lot' on a winning position (only when the rules allow it) -> confirm -> one BUY LIMIT."""
    add = p.get("add")
    key = f"add_draft_{symbol}"
    draft = st.session_state.get(key)
    sym = p["trading_symbol"]
    if add and not (draft and draft["trading_symbol"] != sym):
        with row:
            if st.button("Add 1 lot", key=f"add_{sym}", disabled=bool(blocked) or bool(draft), width="stretch",
                         icon=":material/add_circle:",
                         help=f"{add['why']}. Then move the stop to ₹{add['stop']:,.2f} so the whole position can't end in a loss."):
                try:
                    quote = provider.get_option_quote(sym)
                except Exception as exc:
                    st.error(f"Couldn't get a fresh price: {exc}")
                    return
                price = budget.limit_price(quote, expected=p.get("ltp"))
                if not price:
                    st.error("No sensible live price for this contract right now. Press Refresh and try again.")
                    return
                st.session_state[key] = {"trading_symbol": sym, "qty": add["qty"], "price": price,
                                         "product": p.get("product"), "stop": add["stop"], "created": time.time()}
                st.rerun()   # whole page, so the 3-second loop pauses while you confirm
    if not draft or draft["trading_symbol"] != sym:
        return
    with st.container(border=True):
        cost = draft["qty"] * draft["price"]
        st.markdown(f"**Confirm: ADD 1 lot of {sym}** ({draft['qty']} qty at limit **₹{draft['price']:,.2f}** ≈ "
                    f"**₹{cost:,.0f}** + charges, {draft['product']}).")
        st.caption(f"After it fills, move your stop-loss to ₹{draft['stop']:,.2f} (the new average) so the whole "
                   "position can't turn into a loss.")
        stale = time.time() - draft["created"] > 60
        if stale:
            st.warning("This price is over a minute old. Cancel and press Add again.")
        c1, c2 = st.columns(2)
        confirm = c1.button("Confirm add", type="primary", width="stretch", disabled=stale or bool(blocked),
                            key=f"confirm_add_{sym}")
        if c2.button("Cancel", width="stretch", key=f"cancel_add_{sym}"):
            st.session_state.pop(key, None)
            st.rerun()
    if confirm:
        st.session_state.pop(key, None)   # one click = at most one order
        reference = "TA" + time.strftime("%y%m%d%H%M%S") + f"{int(time.time() * 1000) % 100:02d}"
        try:
            r = provider.place_option_buy(sym, draft["qty"], draft["price"], draft["product"], reference)
        except Exception as exc:
            st.error(f"Order not placed: {exc}")
            return
        msg = (f"Add sent: BUY {draft['qty']} {sym} @ ₹{draft['price']:,.2f}. "
               f"Status: {r.get('order_status') or 'unknown'} (id {r.get('groww_order_id')}).")
        st.session_state.setdefault("orders_today", []).insert(0, (time.strftime("%H:%M"), msg))
        st.success(msg + f" Then set the stop-loss to ₹{draft['stop']:,.2f}.")
        st.toast(msg, icon=":material/check_circle:", duration="long")


def exit_controls(p, blocked, row):
    """Exit button for one bought position -> confirm box -> one SELL LIMIT for the chosen quantity."""
    key = f"exit_draft_{symbol}"
    draft = st.session_state.get(key)
    lot = config.SYMBOLS[symbol].get("lot_size", 1)
    sym = p["trading_symbol"]
    name = f"{p['strike']:.0f} {p['side']}" if p.get("strike") else sym

    with row:
        if st.button(f"Exit {p['quantity']:.0f}", key=f"exit_{sym}", disabled=bool(blocked) or bool(draft), width="stretch",
                     icon=":material/logout:"):
            try:
                quote = provider.get_option_quote(sym)
            except Exception as exc:
                st.error(f"Couldn't get a fresh price: {exc}")
                return
            price = budget.exit_price(quote, expected=p.get("ltp"))
            if not price:
                st.error("No sensible live price for this contract right now. Press Refresh and try again.")
                return
            st.session_state[key] = {
                "trading_symbol": sym, "label": name, "held": int(p["quantity"]),
                "price": price, "avg": p.get("avg_price"), "product": p.get("product"), "created": time.time(),
                "suggested": int(p.get("exit_qty") or p["quantity"]),
                # a stop-loss set in the Groww app: cancelled first, so it can't sell again after the exit
                "ext_prot": p["protection"] if (p.get("protection") or {}).get("external") else None,
            }
            st.rerun()   # whole page, so the 3-second loop pauses while you confirm

    if not draft or draft["trading_symbol"] != sym:
        return

    with st.container(border=True):
        st.markdown(f"**Confirm: EXIT {draft['label']}** ({draft['trading_symbol']}, {draft['product']})")
        step = lot if draft["held"] % lot == 0 else 1
        default = min(max(draft.get("suggested") or draft["held"], step), draft["held"])
        qty = st.number_input("Quantity to sell", min_value=step, max_value=draft["held"], value=default,
                              step=step, key=f"exit_qty_{sym}")
        if default < draft["held"]:
            st.caption(f"Pre-filled with the suggested partial exit ({default} of {draft['held']}); change it if you like.")
        value = qty * draft["price"]
        pnl = (draft["price"] - draft["avg"]) * qty if draft.get("avg") else None
        st.markdown(
            f"Sell {qty} at limit **₹{draft['price']:,.2f}** = about **₹{value:,.0f}**"
            + (f", P&L about **₹{pnl:,.0f}**" if pnl is not None else "")
            + " (before charges)."
        )
        if draft.get("ext_prot"):
            st.caption(f"Your stop-loss at ₹{draft['ext_prot']['stop']:,.2f} (set in the Groww app) is cancelled "
                       "first, so it can't sell again after this exit and open a short.")
        stale = time.time() - draft["created"] > 60
        if stale:
            st.warning("This price is over a minute old. Cancel and press Exit again.")
        c1, c2 = st.columns(2)
        confirm = c1.button("Confirm exit", type="primary", width="stretch", disabled=stale or bool(blocked),
                            key=f"confirm_exit_{sym}")
        if c2.button("Cancel", width="stretch", key=f"cancel_exit_{sym}"):
            st.session_state.pop(key, None)
            st.rerun()

    if confirm:
        st.session_state.pop(key, None)   # one click = at most one order
        prot = protection.get(draft["trading_symbol"]) or (
            draft.get("ext_prot") if (draft.get("ext_prot") or {}).get("id") else None)
        if prot:   # a stop-loss left at Groww could sell again after this exit and open a short
            try:
                provider.cancel_protection(prot)
                protection.forget(draft["trading_symbol"])
                st.info("Cancelled the stop-loss at Groww first. If you keep part of the position, place it again.")
            except Exception as exc:
                st.error(f"Exit not sent: couldn't cancel the stop-loss at Groww first ({exc}). "
                         "Cancel it in the Groww app, then exit.")
                return
        reference = "TX" + time.strftime("%y%m%d%H%M%S") + f"{int(time.time() * 1000) % 100:02d}"
        try:
            response = provider.place_option_sell(draft["trading_symbol"], qty, draft["price"], draft["product"], reference)
        except Exception as exc:
            st.error(f"Exit order not placed: {exc}")
            return
        msg = (f"Exit sent: SELL {qty} {draft['trading_symbol']} @ ₹{draft['price']:,.2f}. "
               f"Status: {response.get('order_status') or 'unknown'} (id {response.get('groww_order_id')}).")
        st.session_state.setdefault("orders_today", []).insert(0, (time.strftime("%H:%M"), msg))
        st.success(msg + " Check it in the Groww app; if the price runs away, the limit order may wait.")
        st.toast(msg, icon=":material/check_circle:", duration="long")


def buy_panel(result, rec, market_open, suggested_cards=None, prefix=""):
    """
    Cost of the suggested contract, cheaper choices that fit the balance, and a Buy button
    inside every contract card (the suggested card is drawn by the caller and passed in as html).
    """
    plan = budget.buy_plan(rec, [result.get("chain"), result.get("next_chain")], result.get("balance"), symbol,
                           today=f"{result['asof']:%Y-%m-%d}")
    blocked = orders_blocked_reason(market_open)
    draft_key = f"order_draft_{prefix}{symbol}"
    draft = st.session_state.get(draft_key)
    sug_slot = suggested_cards[0] if suggested_cards else None

    if not plan:
        if sug_slot:
            sug_slot[0].markdown(sug_slot[1], unsafe_allow_html=True)
        return

    # The suggested contract: its Buy button goes inside its own card (left column)
    if sug_slot:
        col, html_ = sug_slot
        with col:
            st.markdown(ui.with_buy_room(html_), unsafe_allow_html=True)
            buy_button(f"{prefix}Suggested", plan["suggested"], plan, blocked, draft, draft_key)

    parts = ui.budget_cards(plan, as_parts=True)
    st.markdown(parts["head"], unsafe_allow_html=True)
    if result.get("balance_error"):
        st.caption(f"Couldn't read your balance: {result['balance_error']}")
    for i, (opt, card) in enumerate(parts["cards"]):
        st.markdown('<div class="tickets solo">' + ui.with_buy_room(card) + "</div>", unsafe_allow_html=True)
        buy_button(f"{prefix}Alt{i}", opt, plan, blocked, draft, draft_key)
    st.markdown(parts["foot"], unsafe_allow_html=True)

    if not draft:
        if blocked:
            st.caption(blocked)
        elif not any(o["lots_affordable"] for o in [plan["suggested"]] + [o for o, _ in parts["cards"]]):
            st.caption("Add money in the Groww app to buy the suggested contract.")
        return
    _confirm_buy(plan, draft, draft_key, blocked, prefix)


def buy_button(tag, opt, plan, blocked, draft, draft_key):
    """'Buy 62800 PE' inside its card -> fresh quote -> the confirm box below."""
    c = opt["contract"]
    can = opt["lots_affordable"] > 0 and not blocked and not draft
    label = f"Buy {c['strike']:.0f} {c['side']}"
    with st.container(key=f"buyin_{symbol}_{tag}"):
        if not st.button(label, key=f"review_{symbol}_{tag}", disabled=not can, icon=":material/shopping_cart:",
                         help=None if opt["lots_affordable"] > 0 else "Not enough balance for 1 lot"):
            return
    try:
        quote = provider.get_option_quote(c["trading_symbol"])
    except Exception as exc:
        st.error(f"Couldn't get a fresh price: {exc}")
        return
    price = budget.limit_price(quote, expected=opt["price"])
    if not price:
        st.error("No sensible live price for this contract right now (missing, or far from the "
                 "premium shown). Press Refresh and try again.")
        return
    fits = int((plan["balance"] or 0) // (price * opt["lot_size"]))
    if fits < 1:
        st.error(f"At the live price (₹{price:,.2f}) one lot costs ₹{price * opt['lot_size']:,.0f}, "
                 "more than your balance.")
        return
    st.session_state[draft_key] = {
        "trading_symbol": c["trading_symbol"], "label": f"{c['strike']:.0f} {c['side']}",
        "expiry": c.get("expiry"), "lot_size": opt["lot_size"], "price": price,
        "max_lots": min(fits, config.ORDER_MAX_LOTS),
        "product": plan["product"], "created": time.time(),
    }
    st.rerun(scope="fragment")


def _confirm_buy(plan, draft, draft_key, blocked, prefix=""):
    # Step 2: confirm
    age = time.time() - draft["created"]
    with st.container(border=True):
        st.markdown(f"**Confirm: BUY {draft['label']}** ({draft['trading_symbol']}, expires {ui.short_date(draft['expiry'])})")
        lots = st.number_input("Lots", min_value=1, max_value=draft["max_lots"], value=1, step=1, key=f"lots_{prefix}{symbol}")
        qty = lots * draft["lot_size"]
        cost = qty * draft["price"]
        bal = plan.get("balance") or 0
        st.markdown(
            f"{qty} qty at limit **₹{draft['price']:,.2f}** = about **₹{cost:,.0f}** "
            f"(+ charges). Balance after ≈ ₹{bal - cost:,.0f}. "
            f"{'Intraday (MIS)' if draft['product'] == 'MIS' else 'Carry forward (NRML)'}."
        )
        stale = age > 60
        if cost > bal:
            st.error("This is more than your balance. Pick fewer lots.")
        if stale:
            st.warning("This price is over a minute old. Cancel and review again.")
        c1, c2 = st.columns(2)
        confirm = c1.button("Confirm buy", type="primary", width="stretch", disabled=stale or bool(blocked) or cost > bal,
                            key=f"confirm_{prefix}{symbol}")
        if c2.button("Cancel", width="stretch", key=f"cancel_{prefix}{symbol}"):
            st.session_state.pop(draft_key, None)
            st.rerun(scope="fragment")

    if confirm:
        st.session_state.pop(draft_key, None)   # one click = at most one order
        reference = "TA" + time.strftime("%y%m%d%H%M%S") + f"{int(time.time() * 1000) % 100:02d}"
        try:
            response = provider.place_option_buy(draft["trading_symbol"], qty, draft["price"], draft["product"], reference)
        except Exception as exc:
            st.error(f"Order not placed: {exc}")
            return
        order_id = response.get("groww_order_id")
        status = response.get("order_status")
        msg = f"Order sent: BUY {qty} {draft['trading_symbol']} @ ₹{draft['price']:,.2f}. Status: {status or 'unknown'} (id {order_id})."
        st.session_state.setdefault("orders_today", []).insert(0, (time.strftime("%H:%M"), msg))
        st.success(msg + " Check it in the Groww app; a limit order may wait until the price comes to it.")
        st.toast(msg, icon=":material/check_circle:", duration="long")

# ============================================================
# THE LIVE PART (re-runs on its own when auto-refresh is on)
# ============================================================

def forecast_live(symbol, fc):
    try:
        import forecast as fmod
        h = ((fc or {}).get("report") or {}).get("trade_horizon") or "30"
        thr = (((fc or {}).get("report") or {}).get("horizons") or {}).get(h, {}).get("threshold")
        return fmod.live_record(symbol, h, thr)
    except Exception:
        return None


@st.cache_resource
def _brief_store():
    return {}


_BRIEFS = _brief_store()


@st.fragment(run_every=min(10, config.AUTO_REFRESH_SECONDS) if auto else None)
def live_view():
    # The bell first: it's drawn at the same place in this section on every run, so it can't swap places with
    # an element that comes and goes (that left a second bell, or an "Updated …" line, in its fixed corner)
    alerts_bell()
    force = st.session_state.pop("force_refresh", False)
    if provider.name != "dummy":
        try:   # keep the Commodities and Stocks reads warm in the background, so those tabs open with data
            import sections
            sections.prefetch(provider)
            sections.alert_new_trades(provider)      # new Commodities / Stocks trades alert here too
        except Exception:
            pass
    # Everything that appears only sometimes (warnings, alert sounds) goes inside containers that are
    # always there. The positions section re-runs on its own every few seconds and finds its place by
    # position on the page: if an element came and went above it, it would draw into the wrong spot
    # (this is what put a position card over the bell).
    # Keep the other index warm, so switching NIFTY <-> BANKNIFTY shows its data at once
    for _other in config.SYMBOLS:
        if _other != symbol and provider.name != "dummy":
            _w = _background()["results"].get(_other)
            if (not _w or time.time() - _w[0] > 240) and cache_key in st.session_state:   # every 4 min
                _refresh_in_background(_other)
    if force and cache_key in st.session_state:
        # Refresh button: read in the background (the button spins meanwhile) instead of making the page wait
        _refresh_in_background(symbol)
        force = False
    with st.container():
        result = fetch(force)
    overall = result["overall"]
    timeframe_analysis = result["timeframes"]

    pending = st.session_state.pop("pending_alerts", None)
    alert_box = st.container()
    if pending:
        alert_box.html(ui.alert_script(" | ".join(pending), urgent=any(
            w in m for m in pending for w in ("STOP", "TARGET", "Exit", "EXIT", "exiting", "turned", "LOSS", "BOOK PROFIT")),
            nonce=time.time()), unsafe_allow_javascript=True)
        for m in pending:
            st.toast(m, icon=":material/notifications_active:", duration="long")

    asof = result["asof"]
    market_open = (
        provider.uses_real_clock
        and asof.weekday() < 5
        and config.MARKET_OPEN <= f"{asof:%H:%M}" < config.FNO_CLOSE   # options trade to 15:45
    )
    line = ui.asof_line(asof, result.get("last_candle"), result.get("chart_last"), result.get("chart_interval"), market_open)
    cut = line.index("</p>") + 4
    # Refresh sits at the start of the "Updated …" line, the same as on Commodities and Stocks
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="asof_row"):
        if st.button("", icon=":material/refresh:", key="refresh_btn"):
            # A flag, not an argument: the live section re-runs on its own every few seconds and
            # Streamlit re-uses the arguments of the last full run, so passing "refresh=True" made
            # every later re-run read Groww again in the foreground (slow, and the tabs lagged).
            st.session_state["force_refresh"] = True
            st.rerun(scope="fragment")
        _t = _background()["threads"].get(symbol)
        spin = ui.SPIN_CSS.replace("KEY", "refresh_btn") if _t is not None and _t.is_alive() else ""   # goes round while reading
        st.markdown(line[:cut].replace('<p class="asof">', '<p class="asof" style="margin:0">') + spin, unsafe_allow_html=True)
    rest = st.container()          # always there, filled only when the line has a second part
    if line[cut:]:
        rest.markdown(line[cut:], unsafe_allow_html=True)

    shutdown_box = st.container()
    if not st.session_state.get("_daily_task_checked"):
        st.session_state["_daily_task_checked"] = True
        try:
            laptop_power.refresh_daily_task()   # older daily shutdowns came back after every wake from sleep
        except Exception:
            pass
    off_at = laptop_power.status(now_ist())
    if not off_at:   # the daily shutdown, once it's within 30 minutes
        daily = laptop_power.next_daily(now_ist())
        off_at = daily if daily and (daily - now_ist()).total_seconds() <= 1800 else None
    if off_at:
      with shutdown_box:
        mins = int((off_at - now_ist()).total_seconds() // 60)
        st.warning(f"Laptop shuts down at {off_at:%H:%M} (in {max(mins, 0)} min). Cancel it under *Laptop* in the left pane.", icon=":material/power_settings_new:")
        warned = st.session_state.setdefault("shutdown_warned", set())
        if mins <= 5 and off_at.isoformat() not in warned:
            warned.add(off_at.isoformat())
            st.toast(f"Laptop shuts down at {off_at:%H:%M}, in {max(mins, 0)} min.", icon=":material/power_settings_new:", duration="long")
            st.html(ui.alert_script(f"Laptop shuts down at {off_at:%H:%M}", urgent=True, nonce=time.time()), unsafe_allow_javascript=True)

    # ---- Three columns on wide screens (stacked on phones / narrow windows):
    #      left = what you hold + setups, middle = the trade decision, right = market pulse
    with st.container(key="main_grid"):
        col_l, col_m, col_r = st.columns([1.15, 1.4, 1], gap="medium")

    with col_l:
        with st.container(key="col_left"):
            st.html(ui.col_head("account_balance_wallet", "Your trades", "Positions, stops and exits"))
            with st.container(key="positions_box"):
                positions_with_exits(result, market_open)
            st.markdown(ui.setups_card(symbol, result.get("setups"), empty_note=True, asof=result.get("asof")), unsafe_allow_html=True)
            st.markdown(ui.levels_card(symbol, result.get("levels_to_watch")), unsafe_allow_html=True)

    with col_r:
        with st.container(key="col_right"):
            st.html(ui.col_head("monitoring", "Market pulse", "Breadth, movers and the day so far"))
            # Before the open (and after the close, for tomorrow): overnight global cues. Always an element
            # here (empty during the session), so the live section below keeps its place
            _now = now_ist()
            gc_html = ""
            if _now.weekday() >= 5 or f"{_now:%H:%M}" < "09:15" or f"{_now:%H:%M}" >= "15:30":
                import global_cues
                import sections
                gc = sections._bg("global_cues", global_cues.get, max_age=300)
                if gc is not None:
                    gc_html = ui.before_open(gc, global_cues.read(gc)[2], _now)
            st.markdown(gc_html, unsafe_allow_html=True)
            nxt = ui.next_event_line(result.get("news"))
            if nxt:
                st.markdown(nxt, unsafe_allow_html=True)
            st.markdown(ui.market_movers(symbol, result.get("movers"), result.get("breadth_all"),
                                         result.get("preopen"), result.get("breadth_trend")), unsafe_allow_html=True)
            st.markdown(ui.day_trend(symbol, overall, result.get("day_stats"), timeframe_analysis,
                                     result.get("long_term")), unsafe_allow_html=True)
            st.markdown(ui.timeframe_tiles(timeframe_analysis), unsafe_allow_html=True)

    with col_m:
      with st.container(key="col_mid"):
        st.html(ui.col_head("insights", "Next move", "Forecast and today's trade"))
        st.markdown(ui.forecast_card(symbol, result.get("forecast"), result.get("forecast_status"),
                                     forecast_live(symbol, result.get("forecast"))), unsafe_allow_html=True)

        fc_rec = (result.get("styles") or {}).get("forecast")
        if fc_rec and fc_rec.get("action") in ("BUY_CALL", "BUY_PUT"):
            with st.container(key="fc_trade"):
                st.html(ui.forecast_trade_head(fc_rec))
                left, right = st.columns(2, gap="small")
                fc_cards = ui.tickets(fc_rec, as_list=True)
                with right:
                    buy_panel(result, fc_rec, market_open, [(left, fc_cards[0])] if fc_cards else None, prefix="fc_")
                with left:
                    for extra in fc_cards[1:]:
                        st.markdown('<div class="tickets solo">' + extra + "</div>", unsafe_allow_html=True)
                st.markdown(ui.reasons(fc_rec), unsafe_allow_html=True)

        if st.session_state.get("trade_style") not in STYLES:      # e.g. "Forecast" from before
            st.session_state.pop("trade_style", None)
        style_label = st.segmented_control(
            "Trade style",
            list(STYLES),
            default=DEFAULT_STYLE,
            key="trade_style",
            label_visibility="collapsed",
            width="stretch",
        ) or DEFAULT_STYLE
        rec = result.get("styles", {}).get(STYLES[style_label]) or result["recommendation"]

        if STYLES[style_label] == "btst":
            st.html(ui.btst_timing_note(now_ist()))

        extras = {"prev_day": result.get("prev_day"), "triangle": result.get("triangle"),
                  "opening_range": result.get("opening_range")}
        st.markdown(ui.signal_card(symbol, rec, result.get("session_closes") or [], result.get("day_stats"), extras),
                    unsafe_allow_html=True)
        # Suggested contract on the left, cost / affordable choices / Buy buttons on the right
        if rec.get("action") in ("BUY_CALL", "BUY_PUT"):
            left, right = st.columns(2, gap="small")
            cards = ui.tickets(rec, as_list=True)
            with right:
                buy_panel(result, rec, market_open, [(left, cards[0])] if cards else None)
            with left:
                for extra in cards[1:]:
                    st.markdown('<div class="tickets solo">' + extra + "</div>", unsafe_allow_html=True)
        else:
            st.markdown(ui.tickets(rec), unsafe_allow_html=True)
        st.markdown(ui.reasons(rec), unsafe_allow_html=True)

    # 3. The three charts, full width under the columns
    st.html(ui.col_head("candlestick_chart", "Charts", "NIFTY spot (5-min) with CALL and PUT premiums (1-min)"
                        if symbol == "NIFTY" else "BANKNIFTY spot (5-min) with CALL and PUT premiums (1-min)"))
    pc = result.get("premium_charts") or {}
    if result.get("premium_error"):
        st.markdown(f'<p class="prem-note" style="color:var(--wait);font-size:.86rem;margin:.2rem 0 .4rem">{ui.escape(result["premium_error"])}'
                    + (f' Showing the CALL and PUT charts from {pc["stale_at"]}.' if pc.get("stale_at") else "")
                    + "</p>", unsafe_allow_html=True)
    if result.get("premium_charts") or result.get("spot_1m") is not None:
        st.markdown(ui.scalper_view(symbol, result.get("premium_charts"), result.get("spot_1m"), result.get("premium"),
                                    result.get("prev_day"), result.get("day_stats"), result.get("triangle"),
                                    result.get("opening_range"),
                                    rec.get("levels") if rec.get("action") != "NO_TRADE" else None),
                    unsafe_allow_html=True)
    else:
        st.markdown(ui.prev_day_line(result.get("prev_day")), unsafe_allow_html=True)
    if result.get("straddle"):
        st.markdown('<div class="tickets solo">' + ui.straddle_card(result["straddle"], symbol) + "</div>",
                    unsafe_allow_html=True)

    # 4. How the model and signals have done (folded away)

    with st.expander("Forecast model: how it was tested", icon=":material/science:"):
        st.markdown(ui.model_report(result.get("forecast"), result.get("forecast_status")), unsafe_allow_html=True)

    with st.expander("Signal log: how the signals did", icon=":material/fact_check:"):
        import signal_log
        log = signal_log.summary()
        if not log:
            st.caption("Nothing yet. Every Buy call / Buy put shown on live data during market hours is "
                       "recorded here, then marked TARGET, STOP or TIMEOUT from the index's 1-minute candles.")
        else:
            names = {"forecast": "Forecast", "scalp": "Scalp", "swing30": "Up to 30 min", "btst": "BTST"}
            st.dataframe(
                pd.DataFrame(log["stats"]).assign(style=lambda d: d["style"].map(names)).rename(columns={
                    "style": "Read", "signals": "Signals", "closed": "Closed", "hit_target": "Hit target",
                    "win_rate_pct": "Win %", "avg_points": "Avg index points"}),
                hide_index=True, width="stretch",
            )
            st.dataframe(log["latest"][["time", "symbol", "style", "action", "spot", "stop", "target", "outcome",
                                        "result_points", "closed_at"]], hide_index=True, width="stretch")
            st.caption("Index points, before costs; options move by about delta x these. Judge a read after "
                       "a few weeks of signals, not a few days.")

    # Floating "News" button, bottom-left (the AI chat is bottom-right)
    with st.container(key="news_fab"):
        with st.popover("News", icon=":material/newspaper:", help="News & events"):
            st.markdown("**News & events**")
            news_data = result.get("news")
            if llm.provider_name() and news_data and "events" in news_data:
                hour = time.strftime("%Y-%m-%d %H")
                brief_key = f"news_brief_{symbol}_{hour}"
                if st.button("Summarise the news (AI)", icon=":material/auto_awesome:", key=f"brief_btn_{symbol}"):
                    with st.spinner("Reading the headlines and events..."):
                        try:
                            _BRIEFS[brief_key] = (time.strftime("%H:%M"), llm.news_brief(news_data, symbol))
                        except Exception as exc:
                            _BRIEFS[brief_key] = (time.strftime("%H:%M"), f"Couldn't write the summary: {exc}")
                if brief_key in _BRIEFS:
                    stamp, text = _BRIEFS[brief_key]
                    st.markdown(llm.safe_markdown(text))
                    st.caption(f"Written at {stamp} from the headlines and events below. It explains possible "
                               "impact; it doesn't change the signals.")
            st.markdown(ui.headlines_block(news_data), unsafe_allow_html=True)
            show_all = st.toggle("Show all calendar events", key=f"all_events_{symbol}")
            st.markdown(ui.news_block(news_data, show_all=show_all), unsafe_allow_html=True)
            st.caption("Signals sit out from 15 min before to 10 min after a high-impact event; BTST warns about "
                       "overnight events and holidays. Headlines don't change the suggestion.")


live_view()

# The sections below use the latest read (they update on the next full page run).
result = st.session_state[cache_key]
overall = result["overall"]
timeframe_analysis = result["timeframes"]
rec = result.get("styles", {}).get(STYLES.get(st.session_state.get("trade_style") or DEFAULT_STYLE, "swing30")) or result["recommendation"]


# ============================================================
# TRADE ASSISTANT (chat)
# ============================================================

# Floating "Ask AI" button in the bottom-right corner; the chat opens above it.
with st.container(key="chat_fab"):
    with st.popover("Ask AI", icon=":material/smart_toy:", help="Ask the AI assistant"):
        st.markdown("**Ask the assistant**")
        assistant = llm.provider_name()
        history = st.session_state.setdefault("chat_history", [])

        if not assistant:
            st.caption(
                "Add ANTHROPIC_API_KEY (Claude) or OPENAI_API_KEY to your .env file and restart "
                "to chat about the current signals."
            )
        else:
            st.caption(
                f"{assistant} sees the rules' latest analysis for "
                + " and ".join(k.removeprefix("analysis_") for k in st.session_state if k.startswith("analysis_"))
                + ". It explains; the decision is yours."
            )

            chat_box = st.container()

            with chat_box:
                for msg in history:
                    with st.chat_message(msg["role"], avatar=":material/person:" if msg["role"] == "user" else ":material/insights:"):
                        st.markdown(llm.safe_markdown(msg["content"]))

            suggestions = [
                "Should I take this trade?",
                "Nearest or next expiry?",
                "NIFTY or BANKNIFTY today?",
                "What would change the signal?",
            ]
            picked = st.pills("Quick questions", suggestions, label_visibility="collapsed", key=f"pill_{len(history)}")
            # Inside a container the input sits here in the page instead of being pinned
            # to the bottom (which also made the page open scrolled down).
            with st.container():
                typed = st.chat_input("Ask about today's trade")
            question = typed or picked

            if question and assistant:
                history.append({"role": "user", "content": question})
                contexts = [
                    llm.analysis_context(st.session_state[k])
                    for k in st.session_state if k.startswith("analysis_")
                ]
                with chat_box:
                    with st.chat_message("user", avatar=":material/person:"):
                        st.markdown(question)
                    with st.chat_message("assistant", avatar=":material/insights:"):
                        try:
                            pieces = llm.chat_stream(llm.assistant_system_prompt(contexts), history[-12:])
                            answer = st.write_stream(llm.safe_markdown(p) for p in pieces)
                        except Exception as exc:
                            answer = f"Couldn't reach {assistant}: {exc}"
                            st.markdown(answer)
                        answer = answer if isinstance(answer, str) else "".join(map(str, answer))
                        answer = answer.replace("\\$", "$")
                history.append({"role": "assistant", "content": answer})

            if history and st.button("Clear chat", icon=":material/delete_sweep:"):
                st.session_state["chat_history"] = []
                st.rerun()


# ============================================================
# DETAILS (collapsed)
# ============================================================

summary = rec.get("chain_summary")

with st.expander("Option chain", icon=":material/table_rows:"):
    if summary:
        if summary["source"] == "synthetic":
            st.caption("Synthetic chain generated for testing. Not real market data.")
        o1, o2, o3 = st.columns(3)
        o1.metric("Expiry", ui.short_date(summary["expiry"]))
        o2.metric("Put/call ratio", summary["pcr"] if summary["pcr"] is not None else "–")
        o3.metric("ATM IV", f"{summary['atm_iv']}%" if summary["atm_iv"] is not None else "–")
        o4, o5 = st.columns(2)
        o4.metric("Heavy call OI (resistance)", f"{summary['call_oi_wall']:.0f}" if summary["call_oi_wall"] else "–")
        o5.metric("Heavy put OI (support)", f"{summary['put_oi_wall']:.0f}" if summary["put_oi_wall"] else "–")

        chain_rows = result["chain"]["rows"] if result.get("chain") else None
        if chain_rows is not None and not chain_rows.empty:
            atm = summary["atm_strike"]
            near = chain_rows.iloc[(chain_rows["strike"] - atm).abs().argsort()[:15]].sort_values("strike")
            st.dataframe(
                near[["ce_oi", "ce_ltp", "ce_delta", "strike", "pe_delta", "pe_ltp", "pe_oi"]].rename(columns={
                    "ce_oi": "Call OI", "ce_ltp": "Call ₹", "ce_delta": "Call Δ", "strike": "Strike",
                    "pe_delta": "Put Δ", "pe_ltp": "Put ₹", "pe_oi": "Put OI",
                }),
                width="stretch",
                hide_index=True,
            )
    elif result.get("chain_error"):
        st.write(f"Option chain unavailable: {result['chain_error']}")
    else:
        st.write("No option chain for this view.")

def generate_ai_explanation(result):
    """Plain-English walk-through of the rules' answer. The model never makes the call."""
    try:
        return llm.chat(
            llm.assistant_system_prompt([llm.analysis_context(result)]),
            [{"role": "user", "content": (
                "Explain this suggestion for a technical reader in under 200 words: the action and "
                "main reasons (or what blocked it), whether 1h/15m/5m agree, option-chain context, "
                "and the key risks. End with one line saying it's rule-based decision support."
            )}],
        )
    except Exception as exc:
        return f"Couldn't write the explanation: {exc}"


ai_key = f"ai_{symbol}"


full_col, link_col, ai_col = st.columns([1, 0.11, 1], gap="small")

with full_col:
    with st.expander("Full analysis", icon=":material/insights:"):
        st.markdown(ui.full_analysis(overall, timeframe_analysis), unsafe_allow_html=True)


with link_col:
    st.markdown(ui.AI_LINK_ARROW, unsafe_allow_html=True)

with ai_col:
    with st.expander("Full analysis in simple words", icon=":material/auto_awesome:"):
        st.caption("The AI explains the rules' answer. It does not make the decision.")
        if st.button("Write explanation", width="stretch"):
            with st.spinner("Writing..."):
                st.session_state[ai_key] = generate_ai_explanation(result)
        if ai_key in st.session_state:
            st.markdown(llm.safe_markdown(st.session_state[ai_key]))


# ============================================================
# LAPTOP POWER, in the left pane (shut the home laptop down from the phone)
# ============================================================
with st.sidebar:
    st.divider()
    st.markdown("**Laptop**")
    if not laptop_power.supported():
        st.caption("Shutdown controls work only when the dashboard runs on the Windows laptop.")
    else:
        now = now_ist()
        scheduled = laptop_power.status(now)
        daily = laptop_power.daily_time()
        if scheduled:
            st.write(f"Shutdown scheduled for **{scheduled:%H:%M}**.")
        elif not daily:
            st.caption("No shutdown scheduled. When the laptop is off, the dashboard and phone access stop; "
                       "switch it on again manually.")

        four = now.replace(hour=16, minute=0, second=0, microsecond=0)
        if st.button("Shut down at 4:00 PM", width="stretch", disabled=now >= four):
            ok, msg = laptop_power.schedule(four, now)
            (st.success if ok else st.error)(msg)
        if st.button("Shut down in 5 min", width="stretch"):
            ok, msg = laptop_power.schedule(now + timedelta(minutes=5), now)
            (st.success if ok else st.error)(msg)
        if st.button("Cancel shutdown", width="stretch", disabled=not (scheduled or laptop_power.next_daily(now))):
            ok, msg = laptop_power.cancel(now)
            (st.success if ok else st.error)(msg)

        if daily:
            st.write(f"**Every weekday at {daily}** the laptop shuts down (2-minute warning; weekends skipped).")
            if st.button("Stop daily shutdown", width="stretch", icon=":material/event_busy:"):
                ok, msg = laptop_power.daily_off()
                (st.success if ok else st.error)(msg)
                if ok:
                    st.rerun()
        elif st.button("Shut down every weekday at 4:00 PM", width="stretch", icon=":material/event_repeat:"):
            ok, msg = laptop_power.daily_on("16:00")
            (st.success if ok else st.error)(msg)
            if ok:
                st.rerun()
        if daily and laptop_power.skipped_today(now):
            st.caption("Today's daily shutdown is cancelled; it runs again next weekday.")
        st.caption("Sound alert 5 minutes before (keep the dashboard open); Windows also warns on the laptop. "
                   "Cancel shutdown skips today's (before or during the countdown); Stop daily shutdown ends the routine.")


st.markdown(
    '<p class="fineprint">Decision support, not financial advice. Option buyers can lose the whole '
    "premium. Paper-trade and check the signal log before acting on any suggestion.</p>",
    unsafe_allow_html=True,
)
