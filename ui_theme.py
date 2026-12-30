"""
Visual layer for the dashboard: CSS theme and small HTML building blocks.

Kept separate from app.py so the page logic stays readable. Everything here
returns HTML strings for st.markdown(..., unsafe_allow_html=True). Lines are
joined without indentation because Markdown treats indented lines as code.
"""

import re
import time
from datetime import datetime
from html import escape

ACCENTS = {
    "BUY_CALL": "#3DDC97",
    "BUY_PUT": "#FF6B81",
    "NO_TRADE": "#F2C14E",
}

VERDICTS = {
    "BUY_CALL": "Buy call",
    "BUY_PUT": "Buy put",
    "NO_TRADE": "No new trade",
}

MAX_POINTS = 7

MODE_TAGS = {
    "scalp": ", scalp (1-minute)",
    "swing30": ", up to 30 minutes",
    "opening": ", opening mode",
    "btst": ", BTST (overnight)",
}  # state 2 + full confirmation + momentum + structure + strength + PCR


CSS = """
<style>
@font-face {
  font-family: 'Inter';
  src: url('app/static/fonts/inter.woff2') format('woff2');
  font-weight: 100 900; font-display: swap;
}

:root {
  --ink: #0E1726;
  --surface: rgba(22, 35, 58, 0.72);
  --line: rgba(148, 170, 210, 0.16);
  --text: #EAF0F8;
  --muted: #93A4BE;
  --call: #3DDC97;
  --put: #FF6B81;
  --wait: #F2C14E;
  --display: 'Inter', system-ui, sans-serif;
  --body: 'Inter', system-ui, sans-serif;
}

.stApp {
  background:
    radial-gradient(1100px 560px at 8% -12%, rgba(20, 184, 166, 0.24), transparent 62%),
    radial-gradient(900px 520px at 108% 6%, rgba(99, 102, 241, 0.24), transparent 60%),
    radial-gradient(800px 600px at 50% 115%, rgba(16, 185, 129, 0.10), transparent 60%),
    linear-gradient(180deg, #0E1726 0%, #0A1220 100%);
  background-attachment: fixed;
  color: var(--text);
  font-family: var(--body);
}
[data-testid="stHeader"] { background: rgba(14, 23, 38, 0.72); backdrop-filter: blur(10px); }
[data-testid="stSidebar"] { background: rgba(10, 18, 32, 0.92); border-right: 1px solid var(--line); }
.block-container { max-width: 1680px; padding-top: 2.2rem; padding-bottom: 4rem; }
/* Streamlit sets its own font on many elements; use Inter everywhere
   (icons keep their icon font because they set it on the icon itself). */
.stApp p, .stApp li, .stApp label, .stApp button, .stApp input, .stApp textarea,
.stApp [data-testid="stMarkdownContainer"],
.stApp [data-testid="stMarkdownContainer"] *,
.stApp [data-testid="stMetric"] *,
.stApp [data-testid="stCaptionContainer"],
.stApp [data-testid="stExpander"] summary,
.stApp [data-testid="stSidebar"] * { font-family: var(--body); }
.stApp [data-testid="stIconMaterial"] { font-family: 'Material Symbols Rounded'; }
.stApp h1, .stApp h2, .stApp h3, .stApp [data-testid="stMarkdownContainer"] h4 { font-family: var(--display); letter-spacing: -0.01em; }

/* ---------- header ---------- */
.brand { display: flex; align-items: center; gap: 12px; margin-bottom: 1rem; }
.brand img { width: 40px; height: 40px; border-radius: 11px; }
.stApp .brand .name { font-family: var(--display); font-size: 1.6rem; font-weight: 700; line-height: 1; }
.brand .pill {
  margin-left: auto; font-size: 0.78rem; font-weight: 600; padding: 5px 10px;
  border-radius: 999px; border: 1px solid var(--line); color: var(--muted);
}
.brand .pill.live { color: var(--call); border-color: rgba(61, 220, 151, 0.35); }
.brand .pill.fake { color: var(--wait); border-color: rgba(242, 193, 78, 0.35); }
.stApp p.asof { color: var(--muted); font-size: 0.86rem; margin: 0.2rem 0 1rem; }
.stApp p.asof.wait { color: var(--muted); margin-top: -0.6rem; font-style: italic; }
/* Left-pane open / close arrows: same round glowing look as the refresh button */
[data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapseButton"] button {
  width: 2.4rem !important; height: 2.4rem !important; border-radius: 10px !important;
  display: inline-flex !important; align-items: center; justify-content: center;
  border: 1px solid rgba(61,220,151,.45) !important;
  background: radial-gradient(circle at 30% 30%, rgba(61,220,151,.28), rgba(61,220,151,.06)) !important;
  box-shadow: 0 0 14px rgba(61,220,151,.18); transition: transform .25s ease, box-shadow .2s ease;
}
[data-testid="stExpandSidebarButton"]:hover, [data-testid="stSidebarCollapseButton"] button:hover {
  transform: scale(1.08); box-shadow: 0 0 20px rgba(61,220,151,.35);
}
[data-testid="stExpandSidebarButton"] span, [data-testid="stSidebarCollapseButton"] button span { color: var(--call) !important; }
[data-testid="stSidebarCollapseButton"] { visibility: visible !important; }
@media (prefers-reduced-motion: reduce) {
  [data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapseButton"] button { transition: none; }
}
/* Keep the index switch and refresh button on one line, also on phones */
.st-key-index_row [data-testid="stHorizontalBlock"] { flex-wrap: nowrap !important; gap: .6rem; }
.st-key-index_row [data-testid="stColumn"]:first-child { flex: 1 1 auto !important; min-width: 0 !important; width: auto !important; }
.st-key-index_row [data-testid="stColumn"]:last-child { flex: 0 0 2.6rem !important; min-width: 2.6rem !important; width: 2.6rem !important; }
/* Small round refresh button, unlike the index switch */
.st-key-asof_row p.asof { margin: 0 !important; padding: 0 !important; }
.st-key-asof_row [data-testid="stMarkdownContainer"] { margin: 0; }
[data-testid="stElementContainer"]:has(.css-only) { display: none !important; }   /* styles / scripts only: no gaps */
/* Switching Index F&O / Commodities / Stocks: hide the old page at once and say it's loading */
body.tr-switching .st-key-main_grid, body.tr-switching .st-key-index_row, body.tr-switching .st-key-asof_row,
body.tr-switching [class*="st-key-secrefresh_"], body.tr-switching .stk, body.tr-switching .cmd, body.tr-switching .pos,
body.tr-switching .sec-note, body.tr-switching .sec-h, body.tr-switching .sec-empty,
body.tr-switching [data-testid="stExpander"], body.tr-switching .col-head { visibility: hidden !important; }
/* Switching NIFTY / BANKNIFTY: hide the old index's page at once until the new one is drawn */
body.tr-idx-switching .st-key-main_grid, body.tr-idx-switching .st-key-asof_row,
body.tr-idx-switching [data-stale="true"] { visibility: hidden !important; }
body.tr-idx-switching .st-key-index_row::after { content: "Loading…"; display: block; margin-top: 1rem;
  color: var(--muted); font-size: .95rem; }
body.tr-switching .st-key-section::after { content: "Loading…"; display: block; margin-top: 1.2rem; color: var(--muted);
  font-size: .95rem; }
[class*="st-key-refresh_btn"] { display: flex; justify-content: flex-end; }
[class*="st-key-refresh_btn"] button {
  width: 2.6rem; height: 2.6rem; min-height: 0; padding: 0; border-radius: 50%;
  border: 1px solid rgba(61,220,151,.45); background: radial-gradient(circle at 30% 30%, rgba(61,220,151,.28), rgba(61,220,151,.06));
  box-shadow: 0 0 14px rgba(61,220,151,.18); transition: transform .5s ease, box-shadow .2s ease;
}
[class*="st-key-refresh_btn"] button:hover { transform: rotate(180deg); box-shadow: 0 0 20px rgba(61,220,151,.35); }
[class*="st-key-refresh_btn"] button:active { transform: rotate(360deg) scale(.92); }
[class*="st-key-refresh_btn"] button span[data-testid="stIconMaterial"] { color: var(--call); font-size: 1.35rem; }
@media (prefers-reduced-motion: reduce) { [class*="st-key-refresh_btn"] button { transition: none; } }

/* ---------- day trend strip ---------- */
.daytrend {
  display: grid; grid-template-columns: 1fr; gap: 4px;
  padding: 14px 18px; border-radius: 20px; margin-bottom: 1rem;
  background: var(--surface); border: 1px solid var(--line);
}
.daytrend .label { color: var(--muted); font-size: 0.82rem; }
.daytrend .bias { font-weight: 800; font-size: 1.2rem; margin-bottom: 4px; color: var(--tone); letter-spacing: -0.01em; }
.daytrend .facts { grid-column: 1 / -1; display: flex; flex-wrap: wrap; gap: 6px 18px; color: var(--muted); font-size: 0.86rem; }
.daytrend .facts b { color: var(--text); font-weight: 600; font-variant-numeric: tabular-nums; }
.daytrend .note { grid-column: 1 / -1; color: var(--muted); font-size: 0.82rem; }
.daytrend .lt { border-top: 1px solid var(--line); margin-top: 10px; padding-top: 10px; display: grid; gap: 4px; }
.daytrend .lt-trend { font-weight: 800; font-size: 1.05rem; }
.daytrend .lt-detail { color: var(--muted); font-size: 0.86rem; }

/* ---------- your positions ---------- */
.pos { padding: 16px 18px; border-radius: 20px; margin-bottom: 1.25rem; background: var(--surface);
  border: 1px solid var(--line); border-left: 4px solid var(--tone); }
.pos .head { display: flex; justify-content: space-between; align-items: baseline; gap: 10px; flex-wrap: wrap; }
.pos .name { font-weight: 800; font-size: 1.3rem; letter-spacing: -0.01em; }
.pos .verdict { font-weight: 800; font-size: 0.85rem; padding: 4px 10px; border-radius: 999px;
  color: var(--tone); border: 1px solid color-mix(in srgb, var(--tone) 45%, transparent); }
.pos .vbox { display: flex; flex-direction: column; align-items: flex-end; gap: 4px; margin-left: auto; }
.pos .vmean { color: var(--muted); font-size: 0.72rem; font-style: italic; text-align: right; white-space: nowrap; line-height: 1.25; }
@media (max-width: 520px) { .pos .vmean { white-space: normal; max-width: 200px; } }   /* phones: may wrap */
.pos .meta { color: var(--muted); font-size: 0.84rem; margin: 2px 0 12px; }
.pos .row { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 10px; }
.pos .row small { display: block; color: var(--muted); font-size: 0.74rem; }
.pos .row strong { font-variant-numeric: tabular-nums; }
.pos .plan, .pos-details .plan { font-size: 0.92rem; line-height: 1.5; margin: 6px 0; }
.pos .act { font-size: .98rem; margin: 10px 0 4px; }
.pos { container-type: inline-size; }
.pos .chips { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin: 12px 0 8px; }
.pos .chip.full { grid-column: 1 / -1; display: flex; justify-content: space-between; align-items: baseline; }
.pos .chip.full small { display: inline; }
@container (max-width: 300px) { .pos .chips { grid-template-columns: 1fr; } }
.pos .chip { border: 1px solid var(--line); border-radius: 12px; padding: 9px 12px; font-size: .9rem; min-width: 0;
  font-variant-numeric: tabular-nums; background: rgba(255,255,255,.025); line-height: 1.35; overflow-wrap: anywhere; }
.pos .chip.wide { grid-column: span 2; }
.pos .chip small { display: block; color: var(--muted); font-size: .72rem; margin-bottom: 2px; }
.pos .chip .sub { display: block; color: var(--muted); font-size: .78rem; }
.pos .chip.bad { border-color: rgba(255,107,129,.35); }
.pos .chip.good { border-color: rgba(61,220,151,.35); }
.pos .chip.on { border-color: rgba(61,220,151,.5); }
.pos .chip.off { border-style: dashed; border-color: rgba(242,193,78,.5); color: #F6D98A; }
.pos-details ul { color: var(--muted); font-size: .9rem; margin: .3rem 0 0 1rem; }
.pos .plan b { font-variant-numeric: tabular-nums; }
.pos ul { margin: 6px 0 0; padding-left: 18px; color: var(--muted); font-size: 0.86rem; }
@media (max-width: 520px) { .pos .row { grid-template-columns: repeat(2, 1fr); } }

/* ---------- levels to watch ---------- */
.watch { padding: 14px 18px; border-radius: 20px; margin-bottom: 1.1rem; background: var(--surface); border: 1px solid var(--line); }
.watch h4 { font-size: 1.05rem; margin: 0 0 8px; }
.watch .row { display: grid; grid-template-columns: 22px 1fr; gap: 2px 8px; padding: 8px 0; border-top: 1px solid var(--line); }
.watch .row:first-of-type { border-top: none; }
.watch .arrow { font-weight: 800; color: var(--tone); }
.watch .what { font-size: 0.95rem; line-height: 1.45; }
.watch .what b { font-variant-numeric: tabular-nums; }
.watch .then { grid-column: 2; color: var(--muted); font-size: 0.86rem; }
.watch .note { color: var(--muted); font-size: 0.8rem; margin-top: 6px; }

/* ---------- signal card (the hero) ---------- */
.signal {
  position: relative; overflow: hidden;
  border-radius: 26px; padding: 22px 22px 16px;
  border: 1px solid color-mix(in srgb, var(--accent) 38%, transparent);
  background:
    radial-gradient(500px 220px at 0% 0%, color-mix(in srgb, var(--accent) 22%, transparent), transparent 70%),
    var(--surface);
  backdrop-filter: blur(6px);
  margin-bottom: 1.1rem;
}
.signal .top { display: flex; justify-content: space-between; gap: 12px; color: var(--muted); font-size: 0.9rem; }
.signal .top b { color: var(--text); font-weight: 700; font-variant-numeric: tabular-nums; }
.stApp .signal .verdict {
  font-family: var(--display); font-weight: 800; color: var(--accent);
  font-size: clamp(3rem, 11vw, 5.2rem); line-height: 0.95; letter-spacing: -0.035em;
  margin: 14px 0 10px;
}
.signal .sub { font-size: 1rem; color: var(--text); max-width: 60ch; }
.pips { display: flex; align-items: center; gap: 5px; margin-top: 12px; color: var(--muted); font-size: 0.85rem; }
.pips i { width: 18px; height: 6px; border-radius: 3px; background: rgba(148, 170, 210, 0.22); display: inline-block; }
.pips i.on { background: var(--accent); }
.pips span { margin-left: 8px; }
.chart { margin-top: 16px; }
.chart .plot { position: relative; height: 150px; margin-right: 84px; }
.chart svg { width: 100%; height: 100%; display: block; overflow: visible; }
.chart svg line, .chart svg .price { vector-effect: non-scaling-stroke; }
.chart .price { fill: none; stroke: var(--accent); stroke-width: 1.6; stroke-linejoin: round; stroke-linecap: round; }
.chart svg { animation: reveal 1.2s ease-out 0.1s both; }
@keyframes reveal { from { clip-path: inset(0 100% 0 0); } to { clip-path: inset(0 0 0 0); } }
@media (prefers-reduced-motion: reduce) { .chart svg { animation: none; } }
.chart .dot { position: absolute; width: 9px; height: 9px; border-radius: 50%; background: var(--accent);
  transform: translate(-50%, -50%); box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 25%, transparent); }
.chart .mark { position: absolute; left: calc(100% + 8px); transform: translateY(-50%);
  font-size: 0.78rem; font-weight: 600; white-space: nowrap; }
.chart .prices { display: flex; flex-wrap: wrap; gap: 4px 16px; margin: 14px 0 6px; color: var(--muted); font-size: 0.8rem; }
.chart .prices b { color: var(--text); font-weight: 600; font-variant-numeric: tabular-nums; }
.chart .mark.muted { color: var(--muted); font-weight: 500; }
.chart .last { position: absolute; left: calc(100% + 8px); transform: translateY(-50%);
  font-size: 0.78rem; font-weight: 700; color: var(--accent); font-variant-numeric: tabular-nums; white-space: nowrap; }
.chart .times { display: flex; justify-content: space-between; margin-right: 84px; margin-top: 6px;
  color: var(--muted); font-size: 0.75rem; font-variant-numeric: tabular-nums; }
@media (max-width: 520px) { .chart .plot { height: 120px; } }
.levels { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-top: 12px; }
.levels div { border-top: 1px solid var(--line); padding-top: 8px; }
.levels small { display: block; color: var(--muted); font-size: 0.78rem; }
.levels strong { font-size: 1.05rem; font-variant-numeric: tabular-nums; }

/* ---------- contract tickets ---------- */
/* Floating assistant button, bottom-right */
/* ---- Alerts bell, top-right corner ---- */
.st-key-alerts_bell { position: fixed; top: .65rem; right: 1.2rem; z-index: 1000005; width: auto !important; }
.st-key-alerts_bell button {
  min-height: 0; height: 2.4rem; padding: 0 .75rem; border-radius: 10px;
  border: 1px solid rgba(242,193,78,.45);
  background: radial-gradient(circle at 30% 30%, rgba(242,193,78,.25), rgba(242,193,78,.05));
  box-shadow: 0 0 14px rgba(242,193,78,.15);
}
.st-key-alerts_bell button p, .st-key-alerts_bell button span { color: #F2C14E !important; font-weight: 700; }
.st-key-alerts_bell button { height: 2.5rem; padding: 0 .8rem; }
.st-key-alerts_bell button span[data-testid="stIconMaterial"] { font-size: 1.4rem !important; }
.st-key-alerts_bell button p { font-size: 1.02rem; }
.bell-list p { margin: .25rem 0; font-size: .86rem; line-height: 1.35; }
.bell-list b { color: var(--muted); font-weight: 600; margin-right: .3rem; }

/* ---- Floating News (bottom-left) and Ask AI (bottom-right): round icon buttons that
        slide open to show their name on hover; a click opens the panel ---- */
.st-key-news_fab, .st-key-chat_fab { position: fixed; bottom: 1.3rem; z-index: 1000; width: auto !important; }
.st-key-news_fab { left: 1.2rem; }
.st-key-chat_fab { right: 1.2rem; }
.st-key-news_fab button, .st-key-chat_fab button {
  position: relative; height: 54px; min-width: 54px; padding: 0 15px; border-radius: 27px;
  border: 1px solid rgba(255,255,255,.16); color: #fff; overflow: hidden;
  transition: padding .25s ease, box-shadow .25s ease, transform .15s ease;
}
.st-key-news_fab button:hover, .st-key-chat_fab button:hover { transform: translateY(-2px); padding: 0 18px; }
.st-key-news_fab button span[data-testid="stIconMaterial"],
.st-key-chat_fab button span[data-testid="stIconMaterial"] { font-size: 1.5rem !important; color: #fff !important; }
/* the name: hidden until hover */
.st-key-news_fab button [data-testid="stMarkdownContainer"],
.st-key-chat_fab button [data-testid="stMarkdownContainer"] {
  max-width: 0; opacity: 0; overflow: hidden; white-space: nowrap; margin-left: 0;
  transition: max-width .28s ease, opacity .2s ease, margin .28s ease;
}
.st-key-news_fab button:hover [data-testid="stMarkdownContainer"],
.st-key-chat_fab button:hover [data-testid="stMarkdownContainer"],
.st-key-news_fab button[aria-expanded="true"] [data-testid="stMarkdownContainer"],
.st-key-chat_fab button[aria-expanded="true"] [data-testid="stMarkdownContainer"] {
  max-width: 120px; opacity: 1; margin-left: .5rem; }
.st-key-news_fab button p, .st-key-chat_fab button p { color: #fff !important; font-weight: 700; font-size: .95rem; }
.st-key-news_fab button div[aria-hidden="true"], .st-key-chat_fab button div[aria-hidden="true"] { display: none; }
/* News: slate "newsprint" disc */
.st-key-news_fab button {
  background: radial-gradient(circle at 30% 25%, #5B6577 0%, #39414F 60%, #2A303B 100%);
  box-shadow: 0 8px 22px rgba(0,0,0,.45), inset 0 1px 0 rgba(255,255,255,.12);
}
.st-key-news_fab button:hover { box-shadow: 0 10px 26px rgba(0,0,0,.5), 0 0 0 4px rgba(148,163,184,.15); }
/* Ask AI: violet-to-green disc with an "online" dot */
.st-key-chat_fab button {
  background: linear-gradient(135deg, #7C5CFF 0%, #3DDC97 100%);
  box-shadow: 0 8px 26px rgba(124,92,255,.35), 0 0 0 4px rgba(124,92,255,.10);
  animation: botGlow 3.2s ease-in-out infinite;
}
.st-key-chat_fab button::before {
  content: ""; position: absolute; top: 9px; right: 11px; width: 7px; height: 7px; border-radius: 50%;
  background: #3DFF9A; box-shadow: 0 0 0 1.5px rgba(26,20,64,.7), 0 0 4px rgba(61,255,154,.7);
}
@keyframes botGlow {
  0%, 100% { box-shadow: 0 8px 26px rgba(124,92,255,.35), 0 0 0 4px rgba(124,92,255,.10); }
  50% { box-shadow: 0 8px 30px rgba(61,220,151,.40), 0 0 0 7px rgba(61,220,151,.10); }
}
@media (prefers-reduced-motion: reduce) {
  .st-key-chat_fab button { animation: none; }
  .st-key-news_fab button, .st-key-chat_fab button,
  .st-key-news_fab button [data-testid="stMarkdownContainer"], .st-key-chat_fab button [data-testid="stMarkdownContainer"] { transition: none; }
}
/* keep page content clear of the two buttons */
.block-container { padding-bottom: 6rem !important; }
[data-testid="stPopoverBody"] { width: min(440px, 94vw) !important; max-height: 72vh; overflow-y: auto; }
.event-line { margin: -0.4rem 0 1rem; color: var(--text); font-size: 0.92rem; display: flex; gap: .5rem; align-items: baseline; }
.event-line .dot { width: .55rem; height: .55rem; border-radius: 50%; background: var(--put); display: inline-block; flex: none; }
.news h4 { margin: .6rem 0 .3rem; font-size: .95rem; }
.news table.events { width: 100%; border-collapse: collapse; font-size: .88rem; }
.news table.events td { padding: .35rem .4rem; border-top: 1px solid rgba(255,255,255,.07); vertical-align: top; }
.news table.events td:first-child { white-space: nowrap; color: var(--muted); font-variant-numeric: tabular-nums; }
.news .imp { display: inline-block; width: .5rem; height: .5rem; border-radius: 50%; background: var(--c); margin-right: .35rem; }
.news .vals, .news .muted, p.muted { color: var(--muted); font-size: .8rem; }
.news ul { padding-left: 1.1rem; font-size: .88rem; }
.news ul.hl li { margin-bottom: .35rem; }
.news a { color: var(--text); text-decoration: none; border-bottom: 1px solid rgba(255,255,255,.2); }
.plot .edge { position: absolute; left: .3rem; font-size: .72rem; color: rgba(196,167,255,.85); }
.plot .edge.top { top: .1rem; }
.plot .edge.bottom { bottom: .1rem; }
.projnote { color: var(--muted); font-size: .78rem; margin-top: .3rem; }
.fc { border: 1px solid rgba(255,255,255,.09); border-radius: 18px; padding: 1rem 1.1rem; margin: .4rem 0 1rem;
  background: linear-gradient(160deg, rgba(90,169,255,.10), rgba(255,255,255,.02)); }
.fc-k { font-size: .9rem; color: var(--text); font-weight: 600; margin-bottom: .55rem; display: flex; align-items: center; gap: .5rem; flex-wrap: wrap; }
.fc-k .fc-tag { font-size: .74rem; font-weight: 800; letter-spacing: .12em; text-transform: uppercase; padding: 3px 9px;
  border-radius: 999px; color: rgb(var(--acc-rgb, 96,165,250)); border: 1.5px solid rgba(var(--acc-rgb, 96,165,250), .7);
  background: rgba(var(--acc-rgb, 96,165,250), .12); }
.fc-row { display: grid; grid-template-columns: 6.5rem 4.6rem 1fr; align-items: center; gap: .6rem; margin: .3rem 0; }
.fc-l { color: var(--muted); font-size: .88rem; }
.fc-head { font-size: 1rem; margin: -.15rem 0 .55rem; }
.fc-p { font-size: 1.35rem; font-weight: 800; font-variant-numeric: tabular-nums; white-space: nowrap; }
.fc-bar { position: relative; height: 8px; border-radius: 99px; background: rgba(255,255,255,.06); }
.fc-bar i { position: absolute; top: 0; bottom: 0; border-radius: 99px; }
.fc-bar b { position: absolute; left: 50%; top: -3px; bottom: -3px; width: 1px; background: rgba(255,255,255,.35); }
.fc-range { margin-top: .5rem; font-size: .95rem; font-variant-numeric: tabular-nums; }
.fc-pull { margin-top: .3rem; font-size: .9rem; color: var(--text); }
.fc-note { margin-top: .5rem; color: var(--muted); font-size: .8rem; }
.fa { font-size: .86rem; line-height: 1.3; }
.fa-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .35rem .8rem; margin-bottom: .5rem; }
.fa-grid small { display: block; color: var(--muted); font-size: .72rem; }
.fa-grid span { font-weight: 600; }
.fa-sr { width: 100%; border-collapse: collapse; margin: .2rem 0 .4rem; font-variant-numeric: tabular-nums; }
.fa-sr th { text-align: left; color: var(--muted); font-weight: 500; font-size: .74rem; padding: .15rem .3rem; }
.fa-sr td { padding: .15rem .3rem; border-top: 1px solid rgba(255,255,255,.06); }
.fa-ev { margin: .2rem 0 0; padding-left: 1rem; }
.fa-ev li { margin: .1rem 0; }
.scalper { margin: .2rem 0 1rem; }
.sc-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: .6rem; }
@media (max-width: 760px) { .sc-grid { grid-template-columns: 1fr; } }
.cc { border: 1px solid rgba(255,255,255,.08); border-top: 2px solid var(--cc); border-radius: 12px; padding: .45rem .5rem .3rem; background: rgba(255,255,255,.015); }
.cc-head { display: flex; gap: .45rem; align-items: baseline; flex-wrap: wrap; font-size: .9rem; }
.cc-head .cc-sub { color: var(--muted); font-size: .76rem; }
.cc-head .cc-px { margin-left: auto; font-variant-numeric: tabular-nums; font-weight: 600; }
.cc-head .cc-px em { font-style: normal; font-size: .78rem; margin-left: .2rem; }
.cc-svg { width: 100%; height: auto; display: block; margin-top: .25rem; }
/* Hover (tap on a phone) to see a chart enlarged */
@media (hover: hover) and (min-width: 761px) {
  .sc-grid { position: relative; }
  .cc { transition: transform .18s ease, box-shadow .18s ease; cursor: zoom-in; position: relative; z-index: 1; }
  .cc:hover { transform: scale(1.75); z-index: 60; box-shadow: 0 18px 60px rgba(0,0,0,.65); background: #111A2C; }
  .sc-grid .cc:nth-child(1) { transform-origin: left center; }
  .sc-grid .cc:nth-child(2) { transform-origin: center center; }
  .sc-grid .cc:nth-child(3) { transform-origin: right center; }
}
@media (max-width: 760px) {
  .cc:active, .cc:focus-within { box-shadow: 0 0 0 1px var(--cc); }
}
@media (prefers-reduced-motion: reduce) { .cc { transition: none; } }
.cc-lab { font: 600 8.5px Inter, system-ui, sans-serif; font-variant-numeric: tabular-nums; }
.cc-lab.mute { fill: rgba(147,164,190,.85); font-weight: 500; }
.cc-lab.dark { fill: #06140D; }
/* Don't grey the page out while it re-reads: it re-runs every few seconds, and the dimming
   made it look frozen right when you were about to press a button */
[data-stale="true"], .stale-element, [data-testid="stAppViewBlockContainer"] [data-stale="true"] *
  { opacity: 1 !important; transition: none !important; }
.movers { background: var(--surface); border: 1px solid var(--line); border-radius: 18px; padding: 14px 18px;
  margin: .6rem 0 1rem; }
.movers .mv-head { display: flex; justify-content: space-between; flex-wrap: wrap; gap: .4rem; font-size: .95rem; }
.movers .mv-head span { color: var(--muted); }
.movers .mv-bar { display: flex; height: 8px; border-radius: 6px; overflow: hidden; margin: .55rem 0 .7rem;
  background: rgba(255,255,255,.05); }
.movers .mv-cols { display: grid; grid-template-columns: 1fr 1fr; gap: 1.2rem; }
.movers small { color: var(--muted); }
.movers ul { list-style: none; margin: .25rem 0 0; padding: 0; }
.movers li { display: flex; justify-content: space-between; padding: .14rem 0; font-size: .92rem;
  border-bottom: 1px solid rgba(255,255,255,.04); font-variant-numeric: tabular-nums; }
.movers .fine { margin-top: .6rem; }
.movers .mv-boxes { display: grid; grid-template-columns: 1fr 1fr 1.45fr 1fr; gap: 6px; margin: .55rem 0 .2rem; }
.movers .bx { border-radius: 10px; padding: 6px 4px; border: 1px solid var(--line); text-align: center; min-width: 0; }
.movers .bx small { display: block; color: var(--muted); font-size: .7rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.movers .bx b { display: block; font-size: clamp(.95rem, 4.6cqi, 1.15rem); font-variant-numeric: tabular-nums;
  white-space: nowrap; }
@container (max-width: 330px) { .movers .mv-boxes { grid-template-columns: 1fr 1fr; } }
.movers .bx.up { background: rgba(61,220,151,.08); border-color: rgba(61,220,151,.35); } .movers .bx.up b { color: var(--call); }
.movers .bx.down { background: rgba(255,107,129,.08); border-color: rgba(255,107,129,.35); } .movers .bx.down b { color: var(--put); }
.movers .bx.flat { background: rgba(242,193,78,.07); border-color: rgba(242,193,78,.3); } .movers .bx.flat b { color: var(--wait); }
.movers .mv-all { padding-bottom: .8rem; margin-bottom: .8rem; border-bottom: 1px solid var(--line); }
.movers .mv-all .mv-extra { margin-top: .55rem; }
.movers .mv-adv b { display: block; font-size: 1.45rem; font-variant-numeric: tabular-nums; }
.movers .mv-adv.wide .mv-bar { margin: .45rem 0 .2rem; }
.movers .mv-extra { grid-column: 1 / -1; display: grid; grid-template-columns: repeat(4, 1fr); gap: .5rem;
  font-variant-numeric: tabular-nums; font-weight: 700; }
.movers .mv-extra small { display: block; color: var(--muted); font-weight: 400; font-size: .72rem; }
@container (max-width: 400px) { .movers .mv-extra { grid-template-columns: 1fr 1fr; } }
.movers li b { white-space: nowrap; margin-left: .5rem; flex-shrink: 0; }
.movers .mv-cols > div { min-width: 0; }
.movers li { margin: 0 !important; gap: .3rem; }
.movers li span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.movers li b .arr { font-style: normal; }
.st-key-col_right .movers li { font-size: .84rem; }
.st-key-col_right .movers li b .arr { display: none; }   /* colour + sign is enough in the narrow column */
.st-key-col_right .movers .mv-cols { gap: .9rem; }
.movers { overflow: hidden; container-type: inline-size; }
/* narrow card: gainers above losers, so full names fit */
@container (max-width: 400px) {
  .movers .mv-cols { grid-template-columns: 1fr !important; gap: .6rem !important; }
  .movers .fine { font-size: .78rem; }
}
.mv-pres { display: grid; grid-template-columns: 1fr 1fr; gap: 1.2rem; padding-bottom: .8rem; margin-bottom: .8rem;
  border-bottom: 1px solid var(--line); }
.mv-pre { font-size: .92rem; line-height: 1.45; }
.mv-pre small { color: var(--muted); display: block; }
.mv-pre .spark { margin-top: .3rem; display: block; }
.setups { background: var(--surface); border: 1px solid var(--line); border-radius: 18px; padding: 14px 18px; margin: 0 0 1rem; }
.setups .mv-head { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap;
  gap: .3rem .8rem; font-size: .95rem; }
.setups .mv-head span { color: var(--muted); font-size: .84rem; }
.setups ul { list-style: none; margin: .5rem 0 0; padding: 0; }
.setups li { display: grid; grid-template-columns: auto 1fr; gap: .7rem; align-items: start; padding: .45rem 0;
  border-top: 1px solid rgba(255,255,255,.05); font-size: .93rem; line-height: 1.45; }
.setups .tag { border: 1px solid; border-radius: 999px; padding: .05rem .55rem; font-size: .78rem; white-space: nowrap; }
.setups .tagcol { display: flex; flex-direction: column; align-items: center; gap: .15rem; min-width: 5.2rem; }
.setups .tagcol .when { font-weight: 700; font-size: .9rem; font-variant-numeric: tabular-nums; }
.setups .tagcol .valid { color: var(--muted); font-size: .74rem; }
.setups .fine { color: var(--muted); font-size: .76rem; margin-top: .4rem; }
@media (max-width: 640px) { .movers .mv-all { grid-template-columns: 1fr 1fr 1fr; }
  .mv-pres { grid-template-columns: 1fr; }
  .movers .mv-cols { grid-template-columns: 1fr; gap: .6rem; }
  .movers .mv-adv.wide { grid-column: 1 / -1; } }
.btst-note { display: flex; gap: .7rem; align-items: flex-start; border-radius: 14px; padding: .75rem 1rem;
  margin: .2rem 0 .8rem; font-size: .95rem; line-height: 1.5; border: 1px solid; }
.btst-note span { font-size: 1.2rem; line-height: 1.3; }
.btst-note.wait { background: rgba(242,193,78,.10); border-color: rgba(242,193,78,.45); color: #F6D98A; }
.btst-note.go { background: rgba(96,165,250,.12); border-color: rgba(96,165,250,.5); color: #BFDBFE; }
.btst-note.info { background: rgba(148,170,210,.08); border-color: var(--line); color: var(--muted); }
/* sign-in: a narrow card in the middle, not the full page width */
.st-key-signin_box { width: 100%; max-width: 440px; margin: max(6vh, calc(50vh - 230px)) auto 0 !important; }
/* "Start Trading": a bold gradient trend arrow (drawn here, so it can be thick and coloured) */
.st-key-signin_box [data-testid="stFormSubmitButton"] [data-testid="stIconMaterial"],
.st-key-signin_box [data-testid="stFormSubmitButton"] button span:has(> [data-testid="stIconMaterial"]) { display: none !important; }
.st-key-signin_box [data-testid="stFormSubmitButton"] button { display: flex; align-items: center; justify-content: center; }
.st-key-signin_box [data-testid="stFormSubmitButton"] button > div, .st-key-signin_box [data-testid="stFormSubmitButton"] button span,
.st-key-signin_box [data-testid="stFormSubmitButton"] [data-testid="stMarkdownContainer"] { display: flex; align-items: center; margin: 0; }
.st-key-signin_box [data-testid="stFormSubmitButton"] button p { display: inline-flex; align-items: center; gap: .55rem;
  line-height: 1.55em; margin: 0; }
.st-key-signin_box [data-testid="stFormSubmitButton"] button p::before { content: ""; width: 1.55em; height: 1.55em;
  background: linear-gradient(120deg, #38BDF8 0%, #818CF8 55%, #E879F9 100%);
  -webkit-mask: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='3.2' stroke-linecap='round' stroke-linejoin='round'><path d='M2.5 17.5l6.5-6.5 4 4 8-8'/><path d='M14.5 7h6.5v6.5'/></svg>") center / contain no-repeat; mask: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='3.2' stroke-linecap='round' stroke-linejoin='round'><path d='M2.5 17.5l6.5-6.5 4 4 8-8'/><path d='M14.5 7h6.5v6.5'/></svg>") center / contain no-repeat;
  filter: drop-shadow(0 0 6px rgba(129,140,248,.65)); }
.st-key-signin_box [data-testid="stFormSubmitButton"] button {
  min-height: 3.4rem; border-radius: 14px; border: 1px solid transparent;
  background: linear-gradient(#141d33, #141d33) padding-box,
              linear-gradient(120deg, #38BDF8, #818CF8 55%, #E879F9) border-box;
  box-shadow: 0 6px 22px rgba(129,140,248,.22); transition: transform .15s ease, box-shadow .15s ease; }
.st-key-signin_box [data-testid="stFormSubmitButton"] button:hover {
  transform: translateY(-1px); box-shadow: 0 10px 30px rgba(129,140,248,.38); }
.st-key-signin_box [data-testid="stFormSubmitButton"] button:active { transform: translateY(0); }
.st-key-signin_box [data-testid="stFormSubmitButton"] button p {
  font-weight: 700; letter-spacing: .01em; font-size: 1.125rem;   /* 18px, two steps up from 14px */
  background: linear-gradient(90deg, #F8FAFC, #E0E7FF 60%, #F5D0FE); -webkit-background-clip: text;
  background-clip: text; color: transparent; }
@media (prefers-reduced-motion: reduce) { .st-key-signin_box [data-testid="stFormSubmitButton"] button { transition: none; } }
.fno-pnl { display: grid; grid-template-columns: 1fr auto; gap: .3rem 1rem; align-items: end; padding: .8rem 1rem;
  margin: 0 0 1rem; border-radius: 16px; border: 1px solid var(--line); background: var(--surface); }
.fno-pnl small { display: block; color: var(--muted); font-size: .74rem; }
.fno-pnl b { font-size: 1.5rem; font-variant-numeric: tabular-nums; }
.fno-pnl .parts { display: flex; gap: 1rem; font-variant-numeric: tabular-nums; font-size: .9rem; text-align: right; }
.fno-pnl .note { grid-column: 1 / -1; color: var(--muted); font-size: .74rem; }
.signal { container-type: inline-size; }
.stApp .signal .verdict.long { font-size: min(5.2rem, 13.5cqi); white-space: nowrap; }
.signal .scope-note { color: var(--muted); font-size: .82rem; margin: -.2rem 0 .6rem; }
/* ---- section switch (Index F&O / Commodities / Stocks): like Groww's top tabs ---- */
.st-key-section { margin: .1rem 0 .9rem; }
.st-key-section button { min-height: 2.6rem; border-width: 0 0 3px 0 !important; border-radius: 0 !important;
  background: transparent !important; border-color: transparent !important; }
.st-key-section button p { font-size: 1.02rem; font-weight: 700; color: var(--muted); }
.st-key-section button[kind="segmented_controlActive"], .st-key-section button[aria-checked="true"] {
  border-bottom-color: rgb(var(--acc-rgb, 96,165,250)) !important; background: transparent !important; box-shadow: none !important; }
.st-key-section button[kind="segmented_controlActive"] p, .st-key-section button[aria-checked="true"] p { color: var(--text); }
[data-testid="stButtonGroup"]:has(.st-key-section), .st-key-section > div { border-bottom: 1px solid var(--line); }
/* ---- trade style tabs (Scalp / Up to 30 min / BTST): the page's main control ---- */
.st-key-trade_style button { border-width: 2px !important; border-style: solid !important; border-color: rgba(var(--acc-rgb, 96,165,250), .6) !important;
  min-height: 2.75rem; font-weight: 700; }
.st-key-trade_style button p { font-size: 1rem; font-weight: 700; }
.st-key-trade_style button[kind="segmented_controlActive"], .st-key-trade_style button[aria-checked="true"] {
  border-color: rgb(var(--acc-rgb, 96,165,250)) !important; background: rgba(var(--acc-rgb, 96,165,250), .2) !important;
  box-shadow: 0 0 0 1px rgba(var(--acc-rgb, 96,165,250), .35), 0 4px 16px rgba(var(--acc-rgb, 96,165,250), .25); }
/* ---- three-column layout ---- */
.col-head { display: flex; align-items: center; gap: .7rem; margin: .2rem 0 .9rem; padding: .55rem .8rem;
  border-radius: 14px; background: linear-gradient(90deg, rgba(var(--acc-rgb, 96,165,250), .14), rgba(255,255,255,0));
  border-left: 3px solid rgb(var(--acc-rgb, 96,165,250)); }
.col-head .ico { font-family: 'Material Symbols Rounded'; font-size: 1.45rem; color: rgb(var(--acc-rgb, 96,165,250));
  font-variation-settings: 'FILL' 1; line-height: 1; }
.col-head b { display: block; font-size: 1.02rem; letter-spacing: .01em; }
.col-head small { color: var(--muted); font-size: .8rem; }
.empty-note { color: var(--muted); font-size: .9rem; line-height: 1.5; padding: .8rem 1rem; border: 1px dashed var(--line);
  border-radius: 14px; margin: .3rem 0 1rem; }
.setups .empty-note { border: none; padding: .4rem 0 0; margin: 0; }
/* narrow side columns: tighter cards */
.st-key-col_left .pos .row { grid-template-columns: repeat(2, 1fr); row-gap: 10px; }
.st-key-col_left .section-title { font-size: 1.05rem; margin-top: 0; }
.st-key-col_right .movers .mv-all { grid-template-columns: 1fr 1fr 1fr; }
.st-key-col_right .movers .mv-adv.wide { grid-column: 1 / -1; }
.st-key-col_right .mv-pres { grid-template-columns: 1fr; }
.st-key-col_right .movers .mv-cols { gap: .8rem; }
/* below 1250px the columns stack: positions, then the trade, then the market */
@media (max-width: 1250px) {
  .st-key-main_grid [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-col_left) {
    flex-direction: column; }
  .st-key-main_grid [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-col_left) > [data-testid="stColumn"] {
    width: 100% !important; flex: 1 1 auto !important; min-width: 100% !important; }
  .st-key-main_grid [data-testid="stColumn"]:has(.st-key-col_mid) { order: 2; }
  .st-key-main_grid [data-testid="stColumn"]:has(.st-key-col_right) { order: 3; }
  .st-key-col_left .pos .row { grid-template-columns: repeat(4, 1fr); }
}
@media (max-width: 520px) { .st-key-col_left .pos .row { grid-template-columns: repeat(2, 1fr); } }
/* Buy button sits inside the bottom-right of its contract card */
.ticket.has-buy { padding-bottom: 5.2rem; margin-bottom: 0; }   /* room for the button below the contract name */
[class*="st-key-buyin_"] { margin: -4.6rem 18px 1.1rem auto; width: max-content; max-width: calc(100% - 36px);
  position: relative; z-index: 3; }
[class*="st-key-buyin_"] button { border-color: var(--call); background: rgba(46,204,143,.12); }
[class*="st-key-buyin_"] button:hover { background: rgba(46,204,143,.24); }
/* Exit / stop-loss buttons: a footer that continues the position card (grows if the buttons wrap) */
.pos.has-exit { border-bottom: none; border-bottom-left-radius: 0; border-bottom-right-radius: 0; margin-bottom: 0;
  padding-bottom: 8px; }
[class*="st-key-posbtns_"] > div { flex: 1 1 0 !important; min-width: 0 !important; }
[class*="st-key-posbtns_"] > div:has([class*="st-key-posinfo_"]), [class*="st-key-posbtns_"] > [class*="st-key-posinfo_"] {
  flex: 0 0 42px !important; }
[class*="st-key-posbtns_"] button { width: 100%; white-space: nowrap; padding-left: .4rem; padding-right: .4rem; }
[class*="st-key-posbtns_"] button p { font-size: .88rem; }
[class*="st-key-posbtns_"] button > div { justify-content: center; width: 100%; }
.st-key-col_left [class*="st-key-add_"] [data-testid="stIconMaterial"],
.st-key-col_left [class*="st-key-exit_"] [data-testid="stIconMaterial"],
.st-key-col_left [class*="st-key-sl_"] [data-testid="stIconMaterial"] { display: none; }
[class*="st-key-posbtns_"] { margin: -1rem 0 1.5rem; width: auto; padding: 10px 18px 16px; gap: .75rem; flex-wrap: nowrap !important;
  background: var(--surface); border: 1px solid var(--line); border-top: none; border-left: 4px solid var(--muted);
  border-radius: 0 0 20px 20px; align-items: center; }
[class*="st-key-add_"] button { border-color: #60A5FA; color: var(--text); background: rgba(96,165,250,.10); }
[class*="st-key-add_"] button:hover { background: rgba(96,165,250,.22); }
.pos .add-line { font-size: .9rem; color: var(--muted); }
[class*="st-key-exit_"] button { border-color: var(--put); color: var(--text); background: rgba(255,107,127,.10); }
[class*="st-key-exit_"] button:hover { background: rgba(255,107,127,.22); }
[class*="st-key-sl_"] button { border-color: var(--call); color: var(--text); background: rgba(46,204,143,.10); }
[class*="st-key-sl_"] button:hover { background: rgba(46,204,143,.22); }
[class*="st-key-sl_trail_"] { width: max-content; }
.pos .guard { display: block; border-radius: 10px; padding: 6px 10px; font-size: .88rem; }
.pos .guard.on { background: rgba(46,204,143,.10); border: 1px solid rgba(46,204,143,.35); }
.pos .guard.off { background: rgba(255,190,90,.08); border: 1px dashed rgba(255,190,90,.45); }
.section-title .live-tag { font: 500 .74rem Inter, system-ui, sans-serif; color: var(--call); margin-left: .5rem;
  font-variant-numeric: tabular-nums; }
.signal ul.why-not { margin: .35rem 0 0 1.1rem; padding: 0; }
.signal ul.why-not li { margin: .15rem 0; }
.pos small.net { color: var(--muted); font-size: .74rem; font-weight: 500; }
.premiums { margin: 0.2rem 0 1rem; }
.premiums .ptitle { color: var(--muted); font-size: .86rem; margin-bottom: .4rem; }
.premiums .pgrid { display: grid; grid-template-columns: 1fr 1fr; gap: .6rem; }
.premiums .prem { border: 1px solid rgba(255,255,255,.08); border-radius: 12px; padding: .5rem .6rem; }
.premiums .prem .head { display: flex; justify-content: space-between; font-variant-numeric: tabular-nums; }
.premiums svg.mini { width: 100%; height: 60px; display: block; margin: .25rem 0; }
.premiums .chg { color: var(--muted); font-size: .78rem; font-variant-numeric: tabular-nums; }
.premiums .pstate { margin-top: .45rem; font-weight: 600; font-size: .92rem; }
.pd { color: var(--muted); font-size: .84rem; margin-top: .35rem; font-variant-numeric: tabular-nums; }
.pd.solo { margin: -.4rem 0 1rem; }
.budget .bal { display: flex; justify-content: space-between; align-items: baseline; margin: 0.2rem 0 0.6rem; }
.budget .bal small { color: var(--muted); font-size: 0.86rem; }
.budget .bal strong { font-size: 1.25rem; font-variant-numeric: tabular-nums; }
.budget .sugcost { font-size: .95rem; margin: 0 0 .8rem; font-variant-numeric: tabular-nums; }
.budget .fine { color: var(--muted); font-size: 0.78rem; margin: -0.6rem 0 0.8rem; }
.tickets { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; margin-bottom: 1.1rem; }
.ticket {
  container-type: inline-size;
  border-radius: 20px; padding: 16px 18px; background: var(--surface);
  border: 1px solid var(--line); border-left: 4px solid var(--edge);
}
.ticket .head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
.ticket .tag { font-size: 0.82rem; font-weight: 700; color: var(--edge); }
.ticket .exp { font-size: 0.82rem; color: var(--muted); }
.stApp .ticket .strike { font-family: var(--display); font-weight: 700; font-size: 2rem; margin: 6px 0 2px; letter-spacing: -0.02em; }
.ticket .note { color: var(--muted); font-size: 0.86rem; margin: 4px 0 10px; }
.ticket .row { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; }
.ticket .row small { display: block; color: var(--muted); font-size: 0.74rem; }
.ticket .row strong { font-variant-numeric: tabular-nums; font-size: 0.98rem; }
.ticket .row > * { min-width: 0; }
.ticket .row small { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
@container (max-width: 420px) { .ticket .row { grid-template-columns: repeat(2, minmax(0, 1fr)); row-gap: 10px; } }
.ticket .sym { color: var(--muted); font-size: 0.75rem; margin-top: 10px; word-break: break-all; }

/* ---------- reasons ---------- */
.reasons { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px; margin-bottom: 1.1rem; }
.reasons section { background: var(--surface); border: 1px solid var(--line); border-radius: 20px; padding: 14px 16px; }
.stApp .reasons h4 { font-family: var(--display); font-size: 1.05rem; margin: 0 0 8px; color: var(--dot); }
.reasons ul { margin: 0; padding: 0; list-style: none; }
.reasons li { position: relative; padding-left: 16px; margin: 6px 0; font-size: 0.92rem; line-height: 1.45; }
.reasons li::before { content: ""; position: absolute; left: 0; top: 0.55em; width: 7px; height: 7px; border-radius: 50%; background: var(--dot); }

/* ---------- timeframe tiles ---------- */
.tfs { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-bottom: 1.3rem; }
.tf { background: var(--surface); border: 1px solid var(--line); border-radius: 18px; padding: 12px 14px; }
.tf small { color: var(--muted); font-size: 0.78rem; }
.stApp .tf .bias { font-family: var(--display); font-weight: 700; font-size: 1.08rem; color: var(--tone); margin: 2px 0 6px; line-height: 1.15; }
.tf.weak .bias { opacity: 0.7; }
.tf .nums { font-size: 0.82rem; color: var(--muted); font-variant-numeric: tabular-nums; }
.tf .nums b { color: var(--text); font-weight: 600; }
@media (max-width: 520px) {
  .tfs { gap: 8px; }
  .tf { padding: 10px; }
  .tf .bias { font-size: 0.95rem; }
  .ticket .row { grid-template-columns: repeat(2, 1fr); }
}

.stApp .section-title { font-family: var(--display); font-size: 1.25rem; font-weight: 700; margin: 0.4rem 0 0.6rem; }
[data-testid="stExpander"] { background: var(--surface); border: 1px solid var(--line); border-radius: 18px;
  margin: .25rem 0; }
[data-testid="stExpander"] details { border: none; }
.stApp p.fineprint { color: var(--muted); font-size: 0.8rem; line-height: 1.5; margin-top: 1.4rem; max-width: 70ch; }
</style>
"""


def html(*lines):
    """Join HTML without leading indentation (Markdown would make it a code block)."""
    return "".join(line.strip() for line in lines)


def fmt(value, digits=2, prefix=""):
    if not isinstance(value, (int, float)):
        return "–"
    return f"{prefix}{value:,.{digits}f}"


def short_date(text):
    try:
        return datetime.strptime(str(text)[:10], "%Y-%m-%d").strftime("%d %b")
    except ValueError:
        return str(text)


def bias_words(bias):
    bias = str(bias or "NEUTRAL")
    tone = "var(--call)" if "BULL" in bias else "var(--put)" if "BEAR" in bias else "var(--muted)"
    return bias.replace("_", " ").capitalize(), tone


# ============================================================
# BLOCKS
# ============================================================

def brand(provider_name):
    live = provider_name == "groww"
    pill = '<span class="pill live">Live from Groww</span>' if live else '<span class="pill fake">Synthetic test data</span>'
    return html(
        '<div class="brand">',
        '<img src="app/static/apple-touch-icon.png" alt="">',
        '<span class="name">Trading</span>',
        pill,
        "</div>",
    )


def asof_line(asof, last_candle, chart_last=None, chart_interval=None, market_open=False):
    """When the data is from, and a note if today's first 5m candle isn't in yet."""

    def when(ts):
        ts = datetime.fromisoformat(str(ts)[:19])
        return ts.strftime("%H:%M") if ts.date() == asof.date() else ts.strftime("%d %b %H:%M")

    parts = [f"Updated {asof:%d %b, %H:%M} IST"]
    if chart_last:
        parts.append(f"Price line to {when(chart_last)} ({escape(str(chart_interval))} candles)")
    if last_candle:
        parts.append(f"Signal uses 5-min candles to {when(last_candle)}")

    note = ""
    if market_open and last_candle and datetime.fromisoformat(str(last_candle)[:19]).date() != asof.date():
        note = (
            '<p class="asof wait">Waiting for today\'s first 5-minute candle (09:20). Until then the '
            "signal still shows yesterday's last read; the price line is live.</p>"
        )

    return f'<p class="asof">{". ".join(parts)}.</p>{note}'


def plain(text):
    """STRONGLY_BULLISH -> strongly bullish (rule codes read better in sentences)."""
    return re.sub(r"\b[A-Z]+(?:_[A-Z]+)+\b", lambda m: m.group(0).replace("_", " ").lower(), str(text))


SESSION_START, SESSION_END = 9 * 60 + 15, 15 * 60 + 30


def _minute(label):
    """'HH:MM' -> minutes since midnight, or None for other labels (e.g. the previous session's)."""
    try:
        hh, mm = str(label).split(":")
        return int(hh) * 60 + int(mm) if len(str(label)) == 5 else None
    except ValueError:
        return None


def projection(closes, minute_now, end=None):
    """
    Likely range by 15:30 from today's own volatility: the last price
    +/- one standard deviation of 1-minute moves x sqrt(minutes left)
    (about a 68% band). Centred on the last price: it shows how far the
    index usually travels in the time left, not which way.
    """
    end = end or SESSION_END
    if minute_now is None or minute_now >= end - 1:
        return None
    per_min = [c for i, (_, c) in enumerate(closes) if i % 4 == 3]      # each minute's close
    if len(per_min) < 15:
        return None
    moves = [b - a for a, b in zip(per_min, per_min[1:])]
    mean = sum(moves) / len(moves)
    sd = (sum((m - mean) ** 2 for m in moves) / (len(moves) - 1)) ** 0.5
    left = end - minute_now
    band = sd * left ** 0.5
    last = closes[-1][1]
    return {"from": minute_now, "to": end, "last": last, "band": band, "low": last - band, "high": last + band, "left": left}


def sparkline(closes, levels, accent, stats=None, extras=None):
    """
    Price line for the latest session, with stop and target, yesterday's
    open / high / low / close, the 5-min triangle trendlines when there is
    one, and the likely range for the rest of the day (a shaded cone).

    The SVG stretches to the card (lines keep their thickness); labels are
    HTML so they stay the same size on a phone and a wide screen.
    """

    if len(closes) < 2:
        return ""
    extras = extras or {}
    prices = [c for _, c in closes]

    # x axis: clock time 09:15-15:30 when the points are today's, else evenly spaced
    mins = [_minute(t) for t, _ in closes]
    timed = all(m is not None for m in mins)
    w_start, w_end = SESSION_START, SESSION_END
    if timed:
        xs, seen = [], {}
        for m in mins:
            seen[m] = seen.get(m, -1) + 1
            xs.append(m + seen[m] / 4)
        # Zoom to the trade's time frame: e.g. a scalp shows the last 30 min and the next 10
        past, ahead = extras.get("window") or (None, None)
        now_m = xs[-1]
        if past is not None:
            w_start = max(SESSION_START, now_m - past)
        if ahead is not None:
            w_end = min(SESSION_END, max(now_m + ahead, now_m + 1))
        keep = [i for i, v in enumerate(xs) if v >= w_start]
        closes = [closes[i] for i in keep]
        xs = [xs[i] for i in keep]
        prices = [c for _, c in closes]
        def X(minute):
            return (minute - w_start) / (w_end - w_start) * 1000
        xpts = [X(v) for v in xs]
    else:
        step = 1000 / (len(prices) - 1)
        xpts = [i * step for i in range(len(prices))]
        X = None

    marks = []
    if levels:
        marks = [("Stop-loss", levels.get("stop"), "var(--put)", ""), ("Target", levels.get("target"), "var(--call)", "")]
    prev_close = stats.get("prev_close") if stats else None
    if isinstance(prev_close, (int, float)):
        marks.append(("Prev close", prev_close, "rgba(147, 164, 190, 0.9)", "muted"))
    pdl = extras.get("prev_day") or {}
    yday = [("Y high", pdl.get("high")), ("Y low", pdl.get("low")), ("Y open", pdl.get("open"))]
    orng = extras.get("opening_range") or {}
    if orng:
        marks += [("First 5m high", orng.get("high"), "#5AA9FF", "orh"), ("First 5m mid", orng.get("mid"), "rgba(90,169,255,.75)", "orm"),
                  ("First 5m low", orng.get("low"), "#5AA9FF", "orl")]
    marks = [m for m in marks if isinstance(m[1], (int, float))]
    # Only lines near the visible prices (stop-loss and target always): the rest just squash the chart
    p_lo, p_hi = min(prices), max(prices)
    p_span = max(p_hi - p_lo, p_hi * 0.001)
    marks = [m for m in marks if m[0] in ("Stop-loss", "Target") or p_lo - p_span <= m[1] <= p_hi + p_span]

    proj = (projection(closes, int(xs[-1]), w_end) if X and extras.get("projection", True) and w_end > xs[-1] + 1
            else None)

    core = prices + [m[1] for m in marks] + ([proj["low"], proj["high"]] if proj else [])
    lo, hi = min(core), max(core)
    span = hi - lo or 1
    # yesterday's levels join the scale only if they're near; far ones get an edge label
    near = [(n, v) for n, v in yday if isinstance(v, (int, float)) and lo - span * 0.3 <= v <= hi + span * 0.3]
    far = [(n, v) for n, v in yday if isinstance(v, (int, float)) and (n, v) not in near]
    lo = min([lo] + [v for _, v in near])
    hi = max([hi] + [v for _, v in near])
    pad = (hi - lo) * 0.08 or 1
    lo, hi = lo - pad, hi + pad

    def y(v):  # 0 (top) .. 100 (bottom)
        return 100 - (v - lo) / (hi - lo) * 100

    pts = " ".join(f"{x:.1f},{y(v):.2f}" for x, v in zip(xpts, prices))
    end_x = xpts[-1]
    svg = [
        '<svg viewBox="0 0 1000 100" preserveAspectRatio="none" role="img" aria-label="Price today">',
        '<defs><linearGradient id="fill" x1="0" x2="0" y1="0" y2="1">',
        f'<stop offset="0%" stop-color="{accent}" stop-opacity="0.28"/>',
        f'<stop offset="100%" stop-color="{accent}" stop-opacity="0"/>',
        "</linearGradient></defs>",
        f'<polygon points="{xpts[0]:.1f},100 {pts} {end_x:.1f},100" fill="url(#fill)"/>',
    ]

    labels = [(y(prices[-1]), f"{prices[-1]:,.2f}", None, "last")]

    # Likely range for the rest of the day
    if proj:
        x0, x1 = X(proj["from"]), 1000
        svg.append(
            f'<polygon points="{x0:.1f},{y(proj["last"]):.2f} {x1},{y(proj["high"]):.2f} {x1},{y(proj["low"]):.2f}" '
            'fill="rgba(147,164,190,0.13)" stroke="rgba(147,164,190,0.35)" stroke-width="1" stroke-dasharray="2 4" '
            'vector-effect="non-scaling-stroke"/>'
        )
        svg.append(f'<line x1="{x0:.1f}" x2="1000" y1="{y(proj["last"]):.2f}" y2="{y(proj["last"]):.2f}" '
                   'stroke="rgba(147,164,190,0.5)" stroke-width="1" stroke-dasharray="1 5" vector-effect="non-scaling-stroke"/>')

    for name, value, colour, cls in marks:
        dash = "3 4" if cls == "muted" else "5 5"
        svg.append(f'<line x1="0" x2="1000" y1="{y(value):.2f}" y2="{y(value):.2f}" stroke="{colour}" stroke-width="1" stroke-dasharray="{dash}" opacity="0.85" vector-effect="non-scaling-stroke"/>')
        labels.append((y(value), name, colour, cls))

    ycol = "rgba(196, 167, 255, 0.85)"
    for name, value in near:
        svg.append(f'<line x1="0" x2="1000" y1="{y(value):.2f}" y2="{y(value):.2f}" stroke="{ycol}" stroke-width="1" stroke-dasharray="1 4" vector-effect="non-scaling-stroke"/>')
        labels.append((y(value), name, ycol, "yday"))

    # Triangle trendlines from the 5-min chart
    tri = extras.get("triangle")
    if tri and X and tri.get("t_last"):
        import pandas as pd
        t_last = pd.Timestamp(tri["t_last"])
        t_start = pd.Timestamp(tri["t_start"])
        m_last = t_last.hour * 60 + t_last.minute + 5
        m_start = (t_start.hour * 60 + t_start.minute) if t_start.date() == t_last.date() else SESSION_START
        m_start = max(m_start, w_start)
        m_end = min(m_last + 30, w_end)
        for key, slope in (("upper_now", "upper_slope_min"), ("lower_now", "lower_slope_min")):
            v_at = lambda m: tri[key] + tri[slope] * (m - m_last + 5)
            svg.append(
                f'<line x1="{X(m_start):.1f}" y1="{y(v_at(m_start)):.2f}" x2="{X(m_end):.1f}" y2="{y(v_at(m_end)):.2f}" '
                'stroke="#F5C451" stroke-width="1.5" opacity="0.9" vector-effect="non-scaling-stroke"/>'
            )
        labels.append((y(v_at(m_end)), f"{tri['type']} triangle", "#F5C451", "yday"))

    svg += [f'<polyline class="price" points="{pts}"/>', "</svg>"]

    # Space the right-hand labels at least GAP apart, keeping them inside the chart
    GAP = 11
    ordered = sorted(labels, key=lambda l: l[0])
    pos_list = []
    for pos, *_ in ordered:
        pos_list.append(max(pos, pos_list[-1] + GAP) if pos_list else pos)
    overflow = (pos_list[-1] - 100) if pos_list else 0
    if overflow > 0:
        pos_list = [p - overflow for p in pos_list]
        for i in range(len(pos_list)):
            floor = -5 + i * GAP
            pos_list[i] = max(pos_list[i], floor)
    spans = []
    for pos, (_, text, colour, cls) in zip(pos_list, ordered):
        if cls == "last":
            spans.append(f'<span class="last" style="top:{pos:.2f}%">{text}</span>')
        else:
            spans.append(f'<span class="mark {cls}" style="top:{pos:.2f}%;color:{colour}">{escape(text)}</span>')
    for top in (True, False):
        group = [(n, v) for n, v in far if (v > hi) == top]
        if group:
            text = ", ".join(f"{n.replace('Y ', '')} {fmt(v)}" for n, v in group)
            spans.append(f'<span class="edge {"top" if top else "bottom"}">{"↑" if top else "↓"} Yesterday {escape(text)}</span>')

    facts = ""
    if stats:
        items = [("High", stats.get("high")), ("Low", stats.get("low")), ("Last", prices[-1]), ("Prev close", prev_close)]
        facts = '<div class="prices">' + "".join(
            f"<span>{name} <b>{fmt(value)}</b></span>" for name, value in items if isinstance(value, (int, float))
        ) + "</div>"
    proj_note = ""
    if proj:
        to = f'{int(proj["to"]) // 60:02d}:{int(proj["to"]) % 60:02d}'
        proj_note = (f'<div class="projnote">Shaded cone: likely range by {to}, about {fmt(proj["low"])} to '
                     f'{fmt(proj["high"])} (68% of days at today\'s volatility). It shows how far, not which way.</div>')

    hhmm = lambda m: f"{int(m) // 60:02d}:{int(m) % 60:02d}"
    left_label = closes[0][0] if not timed else hhmm(w_start)
    right_label = closes[-1][0] if not timed else hhmm(w_end)
    dot_left = end_x / 10
    return html(
        '<div class="chart">',
        facts,
        '<div class="plot">',
        "".join(svg),
        f'<span class="dot" style="left:{dot_left:.2f}%;top:{y(prices[-1]):.2f}%"></span>',
        "".join(spans),
        "</div>",
        f'<div class="times"><span>{escape(left_label)}</span><span>{escape(right_label)}</span></div>',
        proj_note,
        "</div>",
    )


# (minutes of past shown, minutes ahead for the range cone); None = from 09:15 / to 15:30
CHART_WINDOWS = {"scalp": (30, 10), "forecast": (90, 30), "swing30": (90, 30), "opening": (45, 30), "btst": (None, 0)}


def btst_timing_note(now):
    """When to look at BTST: the suggestion firms up only in the last 15 minutes of the session."""
    import config
    hm = (now.hour, now.minute)
    start = tuple(int(x) for x in config.BTST_START.split(":"))
    stop = tuple(int(x) for x in config.BTST_STOP.split(":"))
    weekday = now.weekday() < 5
    if weekday and (9, 0) <= hm < start:
        icon, tone, text = "⏰", "wait", (f"<b>Come back at {config.BTST_START} for the BTST suggestion.</b> "
                                         "BTST depends on how the day closes, so until then this is only a lean "
                                         f"and a late move can change it. Best window: {config.BTST_START}–{config.BTST_STOP}.")
    elif weekday and start <= hm <= stop:
        icon, tone, text = "✅", "go", (f"<b>BTST window is open ({config.BTST_START}–{config.BTST_STOP}).</b> "
                                        "This is the time to decide; the suggestion below is final for today.")
    elif weekday and stop < hm < tuple(int(x) for x in config.FNO_CLOSE.split(":")):
        icon, tone, text = "⌛", "wait", ("<b>BTST window has passed.</b> Buying now leaves little time to get a "
                                         "fair price before the close.")
    else:
        icon, tone, text = "🌙", "info", (f"<b>Market closed.</b> This shows how the last session closed, for planning. "
                                         f"Check BTST between {config.BTST_START} and {config.BTST_STOP} on a trading day.")
    return f'<div class="btst-note {tone}"><span>{icon}</span><div>{text}</div></div>'


def signal_card(symbol, rec, closes, stats=None, extras=None):
    action = rec["action"]
    accent = ACCENTS[action]
    levels = rec.get("levels") or {}

    if action == "NO_TRADE":
        blockers = rec.get("blockers") or ["The rules see no clear edge right now."]
        lean = {"BULLISH": ("Leaning call", "var(--call)"), "BEARISH": ("Leaning put", "var(--put)")}.get(rec.get("direction"))
        lean_html = (f'<b class="lean" style="color:{lean[1]}">{lean[0]}</b>, but not worth trading because: '
                     if lean else "<b>No lean either way.</b> ")
        if len(blockers) == 1:
            sub = lean_html + escape(plain(blockers[0]))
        else:   # every reason, so it's clear what would have to change
            sub = lean_html + "<ul class=\"why-not\">" + "".join(f"<li>{escape(plain(b))}</li>" for b in blockers[:4]) + "</ul>"
        meter = ""
    else:
        mode = rec.get("mode")
        side = "rise" if action == "BUY_CALL" else "fall"
        if mode == "opening":
            edge = "above the opening range high" if action == "BUY_CALL" else "below the opening range low"
            sub = f"{symbol} broke {edge} and held there."
        elif mode == "scalp":
            sub = f"A 1-minute momentum burst with the 5-minute trend: a quick {side} scalp."
        elif mode == "btst":
            sub = f"Today is closing {'strong' if action == 'BUY_CALL' else 'weak'}: a {'call' if action == 'BUY_CALL' else 'put'} to hold overnight for tomorrow's open."
        elif mode == "forecast":
            fcx = rec.get("forecast") or {}
            sub = (f"The model gives a {max(fcx.get('p_up', .5), 1 - fcx.get('p_up', .5)) * 100:.0f}% chance {symbol} "
                   f"{side}s over the next {fcx.get('horizon', '30')} minutes.")
        elif mode == "swing30":
            sub = f"5- and 15-minute trends line up for {symbol} to {side} over the next half hour."
        else:
            sub = f"The trend on all three timeframes points to {symbol} continuing to {side}."
        if rec.get("hold"):
            sub += f" Hold {rec['hold']}."
        top = 4 if mode == "opening" else rec.get("max_points", MAX_POINTS)
        filled = max(0, min(rec["points"], top))
        pips = "".join('<i class="on"></i>' if i < filled else "<i></i>" for i in range(top))
        meter = f'<div class="pips">{pips}<span>Confidence {rec["confidence"].lower()}, {rec["points"]} of {top}</span></div>'

    show_levels = action != "NO_TRADE" and levels
    level_row = ""
    if show_levels:
        level_row = html(
            '<div class="levels">',
            f'<div><small>Stop-loss ({symbol})</small><strong>{fmt(levels.get("stop"))}</strong></div>',
            f'<div><small>Target ({symbol})</small><strong>{fmt(levels.get("target"))}</strong></div>',
            f'<div><small>{escape(levels.get("risk_label", "15m ATR"))}</small><strong>{fmt(levels.get("atr_15m"))}</strong></div>',
            "</div>",
        )

    spot = levels.get("spot") if levels else None
    if spot is None and closes:
        spot = closes[-1][1]

    return html(
        f'<div class="signal" style="--accent:{accent}">',
        f'<div class="top"><span>{escape(symbol)}{MODE_TAGS.get(rec.get("mode"), "")}</span><span>Spot <b>{fmt(spot)}</b></span></div>',
        f'<div class="verdict{" long" if action == "NO_TRADE" else ""}">{VERDICTS[action]}</div>',
        ('<div class="scope-note">About opening a trade now, not the positions you already hold '
         '(their own cards say Hold / Exit).</div>' if action == "NO_TRADE" else ""),
        f'<div class="sub">{sub}</div>',
        meter,
        price_facts(closes, stats),
        level_row,
        "</div>",
    )


def ticket(c, tag, edge, note=""):
    stop = c.get("approx_premium_stop")
    target = c.get("approx_premium_target")
    note_html = f'<div class="note">{escape(note)}</div>' if note else ""
    return html(
        f'<div class="ticket" style="--edge:{edge}">',
        f'<div class="head"><span class="tag">{escape(tag)}</span><span class="exp">Expires {short_date(c["expiry"])}</span></div>',
        f'<div class="strike">{c["strike"]:.0f} {escape(c["side"])}</div>',
        note_html,
        '<div class="row">',
        f'<div><small>Premium</small><strong>{fmt(c.get("ltp"), prefix="₹")}</strong></div>',
        f'<div><small>Delta</small><strong>{fmt(c.get("delta"), 2)}</strong></div>',
        f'<div><small>Premium stop-loss</small><strong>{fmt(stop, prefix="₹")}</strong></div>',
        f'<div><small>Premium target</small><strong>{fmt(target, prefix="₹")}</strong></div>',
        "</div>",
        f'<div class="sym">{escape(str(c.get("trading_symbol") or ""))}</div>',
        "</div>",
    )


def tickets(rec, as_list=False):
    """The suggested contract card(s). as_list: [html, ...] so the page can put a Buy button inside the first."""
    contract = rec.get("contract")
    if not contract:
        return [] if as_list else ""

    alert = rec.get("expiry_alert")
    nxt = rec.get("next_contract")
    edge = ACCENTS[rec["action"]]

    if alert:
        cards = [ticket(contract, alert["headline"], "var(--put)", alert["detail"])]
        if nxt:
            cards.append(ticket(nxt, "Better odds: next expiry", "var(--call)", nxt.get("why", "")))
    else:
        cards = [ticket(contract, "Suggested contract", edge)]

    if as_list:
        return cards
    return '<div class="tickets">' + "".join(cards) + "</div>"


def with_buy_room(card_html):
    """Leave space at the bottom of a contract card for its Buy button."""
    return card_html.replace('<div class="ticket"', '<div class="ticket has-buy"', 1)


def budget_cards(plan, as_parts=False):
    """Balance plus what the suggested contract costs (and a cheaper one that fits).
    as_parts: {"head", "cards": [(option, html)], "foot"} so each card can hold its own Buy button."""
    if not plan:
        return {"head": "", "cards": [], "foot": ""} if as_parts else ""

    balance = plan.get("balance")
    lines = [
        '<div class="budget">',
        '<div class="bal"><small>F&amp;O balance to buy options</small>'
        f'<strong>{fmt(balance, prefix="₹") if balance is not None else "not available"}</strong></div>',
    ]

    def card(opt, tag, edge, note):
        c = opt["contract"]
        lots = opt["lots_affordable"]
        if balance is None:
            fit = "Balance unknown"
        elif lots:
            fit = f"{lots} lot{'s' if lots > 1 else ''}"
        else:
            fit = f"Add {fmt(opt['shortfall'], prefix='₹')}"
        return html(
            f'<div class="ticket" style="--edge:{edge}">',
            f'<div class="head"><span class="tag">{escape(tag)}</span><span class="exp">Expires {short_date(c.get("expiry"))}</span></div>',
            f'<div class="strike">{c["strike"]:.0f} {escape(c["side"])}</div>',
            f'<div class="note">{escape(note)}</div>' if note else "",
            '<div class="row">',
            f'<div><small>Premium</small><strong>{fmt(opt["price"], prefix="₹")}</strong></div>',
            f'<div><small>Lot size</small><strong>{opt["lot_size"]}</strong></div>',
            f'<div><small>1 lot costs</small><strong>{fmt(opt["lot_cost"], prefix="₹")}</strong></div>',
            f'<div><small>You can buy</small><strong>{fit}</strong></div>',
            "</div>",
            f'<div class="sym">{escape(str(c.get("trading_symbol") or ""))}</div>',
            "</div>",
        )

    # The suggested contract already has its own card above; here just its cost.
    sug = plan["suggested"]
    fits = balance is not None and sug["lots_affordable"] > 0
    c = sug["contract"]
    if balance is None:
        verdict = ""
    elif fits:
        verdict = f'<span style="color:var(--call)">you can buy {sug["lots_affordable"]} lot{"s" if sug["lots_affordable"] > 1 else ""}</span>'
    else:
        verdict = f'<span style="color:var(--wait)">add {fmt(sug["shortfall"], prefix="₹")} to buy 1 lot</span>'
    lines.append(
        f'<div class="sugcost">Suggested {c["strike"]:.0f} {escape(c["side"])}: 1 lot ({sug["lot_size"]}) costs '
        f'<b>{fmt(sug["lot_cost"], prefix="₹")}</b>{", " + verdict if verdict else ""}.</div>'
    )
    cards, pairs = [], []
    aff = plan.get("affordable")
    if aff:
        d = aff["contract"].get("delta")
        dtxt = fmt(abs(d), 2) if d is not None else "n/a"
        if aff.get("long_shot"):
            pairs.append(aff)
            cards.append(card(
                aff, "Fits your balance: long shot", "var(--wait)",
                f"Far from the price (delta {dtxt}): it gains only if {plan.get('symbol', 'the index')} makes a big, quick move "
                "past this strike. Most options this cheap expire worthless; risk only what you can lose fully.",
            ))
        else:
            pairs.append(aff)
            cards.append(card(
                aff, "Fits your balance", "var(--call)",
                f"Further out of the money (delta {dtxt}): cheaper, "
                "but it moves less with the index and loses value faster.",
            ))
    budget = plan.get("budget")
    for w in plan.get("within_budget") or []:
        d = w["contract"].get("delta")
        pairs.append(w)
        cards.append(card(
            w, f"Within {fmt(budget, 0, prefix='₹')} a lot", "var(--accent, var(--call))",
            f"Strongest strike for about {fmt(budget, 0, prefix='₹')} on this expiry "
            f"(delta {fmt(abs(d), 2) if d is not None else 'n/a'}).",
        ))

    head_len = len(lines)
    if cards and not as_parts:
        lines.append('<div class="tickets">' + "".join(cards) + "</div>")
    if balance is not None and not fits and not aff:
        lines.append('<div class="fine">No nearby strike on this side fits your current balance.</div>')
    if budget and not plan.get("within_budget") and sug["lot_cost"] > budget:
        lines.append(f'<div class="fine">No contract on this side costs under {fmt(budget, 0, prefix="₹")} a lot '
                     "without going too far out of the money (delta under 0.20).</div>")
    lines.append('<div class="fine">Costs are premium × lot size; brokerage and taxes (about ₹20–60 an order) are extra.</div>')
    lines.append("</div>")
    if as_parts:
        return {"head": "".join(lines[:head_len]) + "</div>",
                "cards": list(zip(pairs, cards)),
                "foot": '<div class="budget">' + "".join(lines[head_len:])}
    return "".join(lines)


def next_event_line(news_data):
    """One line under the day trend: the next high-impact event, if any in the next 24 h."""
    from datetime import timedelta
    if not news_data or "events" not in news_data:
        return ""
    now = news_data["now"]
    for e in news_data["events"]:
        if e["impact"] == "High" and e["time"] >= now - timedelta(minutes=10) and e["time"] <= now + timedelta(hours=24):
            mins = (e["time"] - now).total_seconds() / 60
            when = "now" if abs(mins) < 1 else f"in {mins:.0f} min" if 0 < mins < 120 else (
                f"{-mins:.0f} min ago" if mins < 0 else f"{e['time']:%a %H:%M}")
            return html(
                '<div class="event-line">',
                f'<span class="dot"></span><b>Next big event:</b> {escape(e["currency"])} {escape(e["title"])} '
                f'at {e["time"]:%H:%M} IST ({when})',
                "</div>",
            )
    return ""


def headlines_block(news_data, limit=8):
    """The headlines most likely to move Indian indices (by keyword), newest first."""
    hl = (news_data or {}).get("headlines") or []
    top = [h for h in hl if h["score"] >= 3][:limit] or sorted(hl, key=lambda h: -h["score"])[:5]
    out = []
    if top:
        items = []
        for h in top:
            when = f'{h["time"]:%H:%M}' if h.get("time") else ""
            title = escape(h["title"])
            link = f'<a href="{escape(h["link"])}" target="_blank" rel="noopener">{title}</a>' if h.get("link") else title
            items.append(f'<li>{link} <span class="muted">{escape(h["source"])} {when}</span></li>')
        out.append("<h4>Headlines that can move the market</h4><ul class=\"hl\">" + "".join(items) + "</ul>")
    if (news_data or {}).get("headlines_error"):
        out.append(f'<p class="muted">Headlines: {escape(news_data["headlines_error"])}</p>')
    return '<div class="news">' + "".join(out) + "</div>" if out else ""


def news_block(news_data, show_all=False):
    """Events table, NSE holidays and company announcements. Only key events unless show_all."""
    from datetime import timedelta
    import news as news_mod
    if not news_data or "events" not in news_data:
        return f'<p class="muted">News unavailable: {escape(str((news_data or {}).get("error", "")))}</p>'

    now = news_data["now"]
    out = []
    events = [e for e in news_data["events"] if e["time"] >= now - timedelta(hours=12)]
    if not show_all:
        events = [e for e in events if news_mod.is_key_event(e)]
    events = events[:14]
    if events:
        rows = []
        for e in events:
            tone = "var(--put)" if e["impact"] == "High" else "var(--wait)"
            vals = " · ".join(f"{k} {escape(str(e[k]))}" for k in ("actual", "forecast", "previous") if e.get(k))
            rows.append(
                f'<tr><td>{e["time"]:%a %H:%M}</td><td><span class="imp" style="--c:{tone}"></span>{escape(e["currency"])}</td>'
                f'<td>{escape(e["title"] or "")}<div class="vals">{vals}</div></td></tr>'
            )
        title = "Economic calendar (IST)" if show_all else "Key events (IST): high impact, US / China / central banks"
        out.append(f'<h4>{title}</h4><table class="events">' + "".join(rows) + "</table>")
    elif not news_data.get("events_error"):
        out.append('<p class="muted">No key events in the next few days.</p>' if not show_all
                   else '<p class="muted">No high or medium impact events left this week.</p>')
    if news_data.get("events_error"):
        out.append(f'<p class="muted">Forex Factory: {escape(news_data["events_error"])}</p>')

    if news_data.get("holidays"):
        out.append("<h4>NSE holidays</h4><ul>" + "".join(
            f'<li>{escape(h["date"])}: {escape(h.get("name") or "")}</li>' for h in news_data["holidays"]) + "</ul>")
    if news_data.get("announcements"):
        out.append("<h4>Latest from index heavyweights (NSE)</h4><ul>" + "".join(
            f'<li><b>{escape(a["symbol"])}</b> {escape(a["subject"])} <span class="muted">{escape(str(a.get("time") or ""))}</span></li>'
            for a in news_data["announcements"][:12]) + "</ul>")
    if news_data.get("nse_error"):
        out.append(f'<p class="muted">NSE: {escape(news_data["nse_error"])}</p>')
    return '<div class="news">' + "".join(out) + "</div>"


def _mini_line(values, colour, w=300, h=70):
    vals = [float(v) for v in values if v == v]
    if len(vals) < 2:
        return ""
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1
    pts = " ".join(f"{i * w / (len(vals) - 1):.1f},{h - (v - lo) / span * (h - 6) - 3:.1f}" for i, v in enumerate(vals))
    return (f'<svg viewBox="0 0 {w} {h}" preserveAspectRatio="none" class="mini">'
            f'<polyline points="{pts}" fill="none" stroke="{colour}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>')


def premium_panel(charts, read, prev_day=None):
    """ATM CALL and PUT 1-minute premium charts side by side, with the confirmation read."""
    if not charts:
        return ""
    state_text = {
        "CALL_CONFIRMED": ("CALL up, PUT down: buyers confirmed", "var(--call)"),
        "PUT_CONFIRMED": ("PUT up, CALL down: sellers confirmed", "var(--put)"),
        "BOTH_RISING": ("Both rising: volatility, not direction (dicey)", "var(--wait)"),
        "BOTH_FALLING": ("Both falling: time decay, quiet market", "var(--muted)"),
        "MIXED": ("No clear confirmation", "var(--muted)"),
    }.get((read or {}).get("state"), ("–", "var(--muted)"))

    def side(name, df, colour, chg):
        closes = df["close"].tolist()
        first, last = closes[0], closes[-1]
        day = (last / first - 1) * 100 if first else 0
        return html(
            '<div class="prem">',
            f'<div class="head"><b style="color:{colour}">{name}</b><span>₹{last:,.2f}</span></div>',
            _mini_line(closes, colour),
            f'<div class="chg">Today {day:+.1f}% · last 5 min {chg:+.1f}%</div>' if chg is not None else "",
            "</div>",
        )

    strike = charts["strike"]
    out = [
        '<div class="premiums">',
        f'<div class="ptitle">Premium charts, {strike:.0f} CALL and PUT (1-min, expires {short_date(charts.get("expiry"))})</div>',
        '<div class="pgrid">',
        side(f"{strike:.0f} CE", charts["ce"], "var(--call)", (read or {}).get("ce_change_pct")),
        side(f"{strike:.0f} PE", charts["pe"], "var(--put)", (read or {}).get("pe_change_pct")),
        "</div>",
        f'<div class="pstate" style="color:{state_text[1]}">{state_text[0]}</div>',
    ]
    if prev_day:
        out.append(
            f'<div class="pd">Yesterday: open {fmt(prev_day["open"])}, high {fmt(prev_day["high"])}, '
            f'low {fmt(prev_day["low"])}, close {fmt(prev_day["close"])}</div>'
        )
    out.append("</div>")
    return "".join(out)


def prev_day_line(prev_day):
    if not prev_day:
        return ""
    return (f'<div class="pd solo">Yesterday: open {fmt(prev_day["open"])}, high {fmt(prev_day["high"])}, '
            f'low {fmt(prev_day["low"])}, close {fmt(prev_day["close"])}</div>')


def straddle_card(sd, symbol):
    if not sd:
        return ""
    rows = [
        f'<div><small>{sd["strike"]:.0f} CE + PE</small><strong>₹{sd["ce_ltp"]:,.2f} + ₹{sd["pe_ltp"]:,.2f}</strong></div>',
        f'<div><small>Cost (1 lot each)</small><strong>₹{sd["lot_cost"]:,.0f}</strong></div>',
        f'<div><small>Profits above</small><strong>{sd["breakeven_up"]:,.2f}</strong></div>',
        f'<div><small>or below</small><strong>{sd["breakeven_down"]:,.2f}</strong></div>',
    ]
    extra = []
    st_ = sd.get("strangle")
    if st_:
        extra.append(
            f'Cheaper strangle: {st_["ce_strike"]:.0f} CE + {st_["pe_strike"]:.0f} PE for ₹{st_["lot_cost"]:,.0f}, '
            f'profits above {st_["breakeven_up"]:,.2f} or below {st_["breakeven_down"]:,.2f} at expiry.'
        )
    if sd.get("typical_range_left") is not None:
        extra.append(
            f'{symbol} needs to move about {sd["move_needed"]:,.0f} points ({sd["move_needed_pct"]}%) from {sd["strike"]:.0f}; '
            f'a typical day has about {sd["typical_range_left"]:,.0f} points of range left after today\'s move so far.'
        )
    extra.append("Both legs lose value fast on a range-bound expiry; this pays only if the index makes a big move. "
                 "Exit the losing leg or both if the move doesn't come.")
    return html(
        '<div class="ticket" style="--edge:var(--wait)">',
        '<div class="head"><span class="tag">Expiry-day straddle (jodi)</span>'
        f'<span class="exp">Expires today</span></div>',
        '<div class="row">', *rows, "</div>",
        "".join(f'<div class="note">{escape(x)}</div>' for x in extra),
        "</div>",
    )


# ============================================================
# Scalper view: CALL premium | spot | PUT premium, 1-minute candles
# ============================================================

def _rsi(closes, n=14):
    if len(closes) <= n:
        return [None] * len(closes)
    out = [None] * len(closes)
    gains = [max(b - a, 0) for a, b in zip(closes, closes[1:])]
    losses = [max(a - b, 0) for a, b in zip(closes, closes[1:])]
    ag, al = sum(gains[:n]) / n, sum(losses[:n]) / n
    for i in range(n, len(closes)):
        if i > n:
            ag = (ag * (n - 1) + gains[i - 1]) / n
            al = (al * (n - 1) + losses[i - 1]) / n
        out[i] = 100 - 100 / (1 + ag / al) if al else 100.0
    return out


def _ema(values, n=9):
    k, out, e = 2 / (n + 1), [], None
    for v in values:
        e = v if e is None else v * k + e * (1 - k)
        out.append(e)
    return out


def candle_chart(df, title, sub, colour, lines=None, show_n=45, uid="c"):
    """
    1-minute candles with EMA 9 (blue), volume bars and RSI(14), like a broker's
    scalper chart. lines: [(label, price, colour)] drawn across the price area.
    """
    if df is None or len(df) < 3:
        return f'<div class="cc empty"><div class="cc-head"><b>{escape(title)}</b></div><p class="muted">No 1-minute data yet.</p></div>'

    d = df.tail(show_n + 30).reset_index(drop=True)          # extra history so EMA / RSI are warmed up
    o, h, l, c = (d[k].astype(float).tolist() for k in ("open", "high", "low", "close"))
    v = [float(x or 0) for x in (d["volume"] if "volume" in d else [0] * len(d))]
    ema, rsi = _ema(c), _rsi(c)
    start = max(len(d) - show_n, 0)
    o, h, l, c, v, ema, rsi = (x[start:] for x in (o, h, l, c, v, ema, rsi))
    times = [str(t)[11:16] for t in d["timestamp"].iloc[start:]]
    n = len(c)

    W, PT, PB, VT, VB, RT, RB, R = 400, 8, 150, 152, 182, 192, 246, 352   # R = right edge of plot (labels after)
    lines = [(a, b, col) for a, b, col in (lines or []) if isinstance(b, (int, float))]
    lo = min(l + [b for _, b, _ in lines if abs(b - c[-1]) < (max(h) - min(l)) * 1.5])
    hi = max(h + [b for _, b, _ in lines if abs(b - c[-1]) < (max(h) - min(l)) * 1.5])
    pad = (hi - lo) * 0.06 or 1
    lo, hi = lo - pad, hi + pad
    Y = lambda p: PT + (hi - p) / (hi - lo) * (PB - PT)
    step = R / n
    X = lambda i: step * (i + 0.5)
    bw = max(step * 0.62, 1.2)

    g = [f'<svg viewBox="0 0 {W} 262" class="cc-svg" role="img" aria-label="{escape(title)} 1-minute chart">']
    # price lines; labels spaced so they don't sit on each other or on the last-price tag
    visible = sorted([(Y(price), lab, col) for lab, price, col in lines if lo <= price <= hi])
    taken = [Y(c[-1]) - 5, Y(c[-1]) + 5]
    for yy, lab, col in visible:
        g.append(f'<line x1="0" x2="{R}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="{col}" stroke-width=".8" stroke-dasharray="3 3"/>')
    placed = []
    for yy, lab, col in visible:
        ty = yy + 3
        while any(abs(ty - p) < 9 for p in placed) or taken[0] - 4 <= ty <= taken[1] + 4:
            ty += 9
        if ty > PB + 4:
            continue                      # no room: the line stays, its label is dropped
        placed.append(ty)
        g.append(f'<text x="{R + 3}" y="{ty:.1f}" fill="{col}" class="cc-lab">{escape(lab)}</text>')
    # candles
    for i in range(n):
        up = c[i] >= o[i]
        col = "#3DDC97" if up else "#FF6B7F"
        x = X(i)
        g.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{Y(h[i]):.1f}" y2="{Y(l[i]):.1f}" stroke="{col}" stroke-width="1"/>')
        top, bot = Y(max(o[i], c[i])), Y(min(o[i], c[i]))
        g.append(f'<rect x="{x - bw / 2:.1f}" y="{top:.1f}" width="{bw:.1f}" height="{max(bot - top, .8):.1f}" fill="{col}"/>')
    # EMA 9
    g.append('<polyline fill="none" stroke="#5AA9FF" stroke-width="1.3" points="'
             + " ".join(f"{X(i):.1f},{Y(e):.1f}" for i, e in enumerate(ema)) + '"/>')
    # last price tag
    last_col = "#3DDC97" if c[-1] >= o[-1] else "#FF6B7F"
    g.append(f'<line x1="0" x2="{R}" y1="{Y(c[-1]):.1f}" y2="{Y(c[-1]):.1f}" stroke="{last_col}" stroke-width=".6" stroke-dasharray="1 3"/>')
    g.append(f'<rect x="{R + 1}" y="{Y(c[-1]) - 7:.1f}" width="{W - R - 1}" height="14" rx="3" fill="{last_col}"/>')
    g.append(f'<text x="{R + 4}" y="{Y(c[-1]) + 3.5:.1f}" class="cc-lab dark">{c[-1]:,.2f}</text>')
    # price scale (top / bottom)
    if abs(Y(c[-1]) - (PT + 3)) > 14:
        g.append(f'<text x="{R + 3}" y="{PT + 6}" class="cc-lab mute">{hi:,.0f}</text>')
    if abs(Y(c[-1]) - (PB - 3)) > 14:
        g.append(f'<text x="{R + 3}" y="{PB}" class="cc-lab mute">{lo:,.0f}</text>')
    # volume
    vmax = max(v) if v else 0
    if vmax > 0:
        for i in range(n):
            hgt = v[i] / vmax * (VB - VT)
            col = "rgba(61,220,151,.45)" if c[i] >= o[i] else "rgba(255,107,127,.45)"
            g.append(f'<rect x="{X(i) - bw / 2:.1f}" y="{VB - hgt:.1f}" width="{bw:.1f}" height="{hgt:.1f}" fill="{col}"/>')
    # RSI
    RY = lambda r: RT + (100 - r) / 100 * (RB - RT)
    g.append(f'<rect x="0" y="{RT}" width="{R}" height="{RB - RT}" fill="rgba(255,255,255,.025)"/>')
    for lvl in (70, 30):
        g.append(f'<line x1="0" x2="{R}" y1="{RY(lvl):.1f}" y2="{RY(lvl):.1f}" stroke="rgba(147,164,190,.35)" stroke-dasharray="2 3" stroke-width=".7"/>')
    pts = [(X(i), RY(r)) for i, r in enumerate(rsi) if r is not None]
    if len(pts) > 1:
        g.append('<polyline fill="none" stroke="#F5C451" stroke-width="1.1" points="' + " ".join(f"{x:.1f},{y:.1f}" for x, y in pts) + '"/>')
    if rsi[-1] is not None:
        g.append(f'<text x="{R + 3}" y="{RY(rsi[-1]) + 3:.1f}" class="cc-lab" fill="#F5C451">{rsi[-1]:.1f}</text>')
    g.append(f'<text x="2" y="{RT + 9}" class="cc-lab mute">RSI 14</text>')
    # times
    for i in (0, n // 2, n - 1):
        anchor = "start" if i == 0 else ("end" if i == n - 1 else "middle")
        g.append(f'<text x="{X(i):.1f}" y="259" text-anchor="{anchor}" class="cc-lab mute">{times[i]}</text>')
    g.append("</svg>")

    first = float(df["open"].iloc[0])
    chg = (c[-1] / first - 1) * 100 if first else 0
    return html(
        f'<div class="cc" style="--cc:{colour}">',
        f'<div class="cc-head"><b>{escape(title)}</b><span class="cc-sub">{escape(sub)}</span>'
        f'<span class="cc-px">₹{c[-1]:,.2f} <em style="color:{"var(--call)" if chg >= 0 else "var(--put)"}">{chg:+.1f}%</em></span></div>'
        if "CE" in title or "PE" in title else
        f'<div class="cc-head"><b>{escape(title)}</b><span class="cc-sub">{escape(sub)}</span>'
        f'<span class="cc-px">{c[-1]:,.2f} <em style="color:{"var(--call)" if chg >= 0 else "var(--put)"}">{chg:+.2f}%</em></span></div>',
        "".join(g),
        "</div>",
    )


def price_facts(closes, stats):
    """High / low / last / previous close in one line (the charts are in the scalper view below)."""
    if not stats:
        return ""
    last = closes[-1][1] if closes else stats.get("last")
    items = [("High", stats.get("high")), ("Low", stats.get("low")), ("Last", last), ("Prev close", stats.get("prev_close"))]
    return '<div class="chart"><div class="prices">' + "".join(
        f"<span>{name} <b>{fmt(value)}</b></span>" for name, value in items if isinstance(value, (int, float))
    ) + "</div></div>"


def scalper_view(symbol, charts, spot_df, read, prev_day=None, stats=None, tri=None, orng=None, levels=None):
    """CALL premium | spot | PUT premium side by side (stacked on phones)."""
    if spot_df is None and not charts:
        return ""
    spot_lines = []
    if levels:
        spot_lines += [("Stop-loss", levels.get("stop"), "#FF6B7F"), ("Target", levels.get("target"), "#3DDC97")]
    if prev_day:
        spot_lines += [("Y high", prev_day.get("high"), "rgba(196,167,255,.9)"),
                       ("Y low", prev_day.get("low"), "rgba(196,167,255,.9)")]
    if stats and isinstance(stats.get("prev_close"), (int, float)):
        spot_lines.append(("Prev close", stats["prev_close"], "rgba(147,164,190,.9)"))
    if tri:
        spot_lines += [("Tri top", tri.get("upper_now"), "#F5C451"), ("Tri bottom", tri.get("lower_now"), "#F5C451")]
    if orng:
        spot_lines += [("5m high", orng["high"], "#5AA9FF"), ("5m mid", orng["mid"], "rgba(90,169,255,.7)"),
                       ("5m low", orng["low"], "#5AA9FF")]

    parts = []
    if charts:
        k, exp = charts["strike"], short_date(charts.get("expiry"))
        parts.append(candle_chart(charts["ce"], f"{k:.0f} CE", f"{exp}, 1m", "var(--call)", uid="ce"))
    parts.append(candle_chart(spot_df, symbol, "spot, 1m", "var(--text)", spot_lines, uid="spot"))
    if charts:
        parts.append(candle_chart(charts["pe"], f"{k:.0f} PE", f"{exp}, 1m", "var(--put)", uid="pe"))

    state_text = {
        "CALL_CONFIRMED": ("CALL up, PUT down: buyers confirmed", "var(--call)"),
        "PUT_CONFIRMED": ("PUT up, CALL down: sellers confirmed", "var(--put)"),
        "BOTH_RISING": ("Both premiums rising: volatility, not direction (dicey)", "var(--wait)"),
        "BOTH_FALLING": ("Both premiums falling: time decay, quiet market", "var(--muted)"),
        "MIXED": ("Premiums don't confirm either side yet", "var(--muted)"),
    }.get((read or {}).get("state"))
    foot = ""
    if state_text:
        foot = (f'<div class="pstate" style="color:{state_text[1]}">{state_text[0]} '
                f'<span class="muted">(last 5 min: CALL {read["ce_change_pct"]:+.1f}%, PUT {read["pe_change_pct"]:+.1f}%)</span></div>')
    pd_line = ""
    if prev_day:
        pd_line = (f'<div class="pd">Yesterday: open {fmt(prev_day["open"])}, high {fmt(prev_day["high"])}, '
                   f'low {fmt(prev_day["low"])}, close {fmt(prev_day["close"])}</div>')
    return ('<div class="scalper"><div class="sc-grid">' + "".join(parts) + "</div>" + foot + pd_line + "</div>")


# ============================================================
# Forecast card and the model's test report
# ============================================================

def _broad_block(b):
    if not b:
        return ""
    if b.get("loading"):
        return (f'<div class="mv-all muted">Whole market (Nifty 500): reading yesterday\'s closes, '
                f'{b["have"]} of {b["of"]} so far. Ready in a few minutes.</div>')
    up_w, dn_w = b["up"] / b["n"] * 100, b["down"] / b["n"] * 100
    nse = str(b.get("source", "")).startswith("NSE")
    title = "Whole market (NSE, all traded stocks)" if nse else "Whole market (Nifty 500)"
    extra = [(k, lbl) for k, lbl in (("high52", "52-week high"), ("low52", "52-week low"),
                                      ("upper", "Upper circuit"), ("lower", "Lower circuit"))
             if nse and b.get(k) is not None]
    return html(
        '<div class="mv-all">',
        f'<div class="mv-head"><b>{title}</b><span>A/D ratio <b>{b["ad_ratio"]:.2f}</b></span></div>',
        '<div class="mv-boxes">',
        f'<div class="bx up"><small>Advances</small><b>{b["up"]:,}</b></div>',
        f'<div class="bx down"><small>Declines</small><b>{b["down"]:,}</b></div>',
        f'<div class="bx flat"><small>Unchanged</small><b>{b["flat"]:,}</b></div>',
        f'<div class="bx tot"><small>{"Traded" if nse else "Priced"}</small><b>{b["n"]:,}</b></div>',
        "</div>",
        f'<div class="mv-bar"><i style="width:{up_w:.0f}%;background:var(--call)"></i>'
        f'<i style="width:{100 - up_w - dn_w:.0f}%;background:var(--wait);opacity:.6"></i>'
        f'<i style="width:{dn_w:.0f}%;background:var(--put)"></i></div>',
        ('<div class="mv-extra">' + "".join(
            f'<span><small>{lbl}</small><b style="color:{"var(--call)" if k in ("high52", "upper") else "var(--put)"}">'
            f'{"▲" if k in ("high52", "upper") else "▼"} {b[k]:,}</b></span>' for k, lbl in extra)
         + "</div>") if extra else "",
        "</div>",
    )


def preopen_line(symbol, pre, bt=None):
    """Pre-open read + how breadth has moved in the last 30 minutes."""
    bits = []
    if pre:
        col = {"BULLISH": "var(--call)", "BEARISH": "var(--put)"}.get(pre["lean"], "var(--muted)")
        chg = (f'{symbol} {"+" if pre["chg_pct"] >= 0 else "−"}{abs(pre["chg_pct"]):.2f}% · '
               if pre.get("chg_pct") is not None else "")
        bits.append(
            f'<div class="mv-pre"><small>Pre-open ({escape(pre.get("source", ""))})</small>'
            f'<div>{chg}<b style="color:var(--call)">{pre["advances"]} up</b> · '
            f'<b style="color:var(--put)">{pre["declines"]} down</b> · {pre.get("unchanged", 0)} unchanged</div>'
            f'<div style="color:{col}">{escape(pre["text"])}</div></div>')
    if bt:
        arrow = "▲" if bt["change"] > 0 else "▼" if bt["change"] < 0 else "▶"
        col = {"improving": "var(--call)", "worsening": "var(--put)"}.get(bt["word"], "var(--muted)")
        bits.append(
            f'<div class="mv-pre"><small>Breadth since {escape(bt["since"])}</small>'
            f'<div><b style="color:{col}">{arrow} {bt["word"]}</b>: '
            + (f'stocks in the green fell from {bt["from"]} to {bt["to"]}' if bt["to"] < bt["from"]
               else f'stocks in the green rose from {bt["from"]} to {bt["to"]}' if bt["to"] > bt["from"]
               else f'stocks in the green steady at {bt["to"]}') + '</div>'
            f'{_spark(bt["points"])}</div>')
    return '<div class="mv-pres">' + "".join(bits) + "</div>" if bits else ""


def _spark(pts, w=180, h=28):
    if len(pts) < 2:
        return ""
    lo, hi = min(pts + [0]), max(pts + [0])
    span = (hi - lo) or 1
    xy = " ".join(f"{i * w / (len(pts) - 1):.1f},{h - (p - lo) / span * h:.1f}" for i, p in enumerate(pts))
    zero = h - (0 - lo) / span * h
    col = "var(--call)" if pts[-1] >= 0 else "var(--put)"
    return (f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" class="spark">'
            f'<line x1="0" x2="{w}" y1="{zero:.1f}" y2="{zero:.1f}" stroke="rgba(255,255,255,.15)" stroke-dasharray="3 3"/>'
            f'<polyline fill="none" stroke="{col}" stroke-width="1.8" points="{xy}"/></svg>')


def fno_pnl_strip(pnl):
    """Today's F&O P&L across everything (both indices, closed + open), like Groww's Overall P&L."""
    if not pnl:
        return ""
    t = pnl["total"]
    col = "var(--call)" if t >= 0 else "var(--put)"
    sign = lambda v: f'{"+" if v >= 0 else "−"}₹{abs(v):,.2f}'
    return (f'<div class="fno-pnl"><div><small>Today\'s F&amp;O P&amp;L (all trades)</small>'
            f'<b style="color:{col}">{sign(t)}</b></div>'
            f'<div class="parts"><span><small>Booked</small>{sign(pnl["realised"])}</span>'
            f'<span><small>Open ({pnl["open_count"]})</small>{sign(pnl["open"])}</span></div>'
            '<div class="note">Before brokerage and taxes. Same as Overall P&amp;L in Groww\'s F&amp;O positions.'
            + (f' Live · {pnl["live_at"]}.' if pnl.get("live_at") else "")
            + ("" if pnl.get("complete", True) else " One open price is missing, so this may be off.")
            + "</div></div>")


def loss_limit_banner(pnl, limit):
    """'Stop for today' once today's F&O P&L is down by the daily limit; a heads-up at 80% of it."""
    if not pnl or not limit:
        return ""
    t = pnl.get("total")
    if not isinstance(t, (int, float)) or t > -0.8 * limit:
        return ""
    if t <= -limit:
        return (f'<div class="loss-limit hit"><b>Stop for today.</b> Today\'s F&amp;O P&amp;L is −₹{abs(t):,.0f}, past your '
                f'₹{limit:,.0f} daily loss limit. Manage what\'s open (stops placed, exit by plan) and take no new '
                "trades today: trying to win it back quickly usually makes the day worse. New-trade alerts are paused.</div>")
    return (f'<div class="loss-limit near"><b>Close to your daily loss limit:</b> −₹{abs(t):,.0f} of ₹{limit:,.0f}. '
            "Only take a trade that passes every check, and keep it small.</div>")


LOSS_LIMIT_CSS = """<style>
.loss-limit{border-radius:14px;padding:.7rem 1rem;margin:.3rem 0 .8rem;font-size:.92rem;line-height:1.45}
.loss-limit.hit{border:1.5px solid var(--put);background:color-mix(in srgb, var(--put) 12%, transparent)}
.loss-limit.hit b{color:var(--put)}
.loss-limit.near{border:1.5px solid var(--wait);background:color-mix(in srgb, var(--wait) 10%, transparent)}
.loss-limit.near b{color:var(--wait)}
</style>"""


def col_head(icon, title, sub=""):
    """Header at the top of each column: icon, title and a one-line hint."""
    return (f'<div class="col-head"><span class="ico">{escape(icon)}</span>'
            f'<div><b>{escape(title)}</b><small>{escape(sub)}</small></div></div>')


def _hm_plus(hm, minutes):
    try:
        h, m = (int(x) for x in str(hm)[:5].split(":"))
    except ValueError:
        return ""
    t = h * 60 + m + minutes
    return f"{t // 60:02d}:{t % 60:02d}"


def setups_card(symbol, setups, empty_note=False, asof=None):
    """Marubozu and second-dip setups the lead trades on, each with when it formed and how long it counts."""
    rows = []

    def tag(col, word, when, note=""):
        return (f'<div class="tagcol"><span class="tag" style="border-color:{col};color:{col}">{word}</span>'
                f'<span class="when">{escape(when)}</span>' + (f'<span class="valid">{escape(note)}</span>' if note else "")
                + "</div>")
    sd = (setups or {}).get("second_dip")
    if sd:
        col = "var(--call)" if sd["side"] == "BULLISH" else "var(--put)"
        if sd["state"] == "triggered":
            head = tag(col, "Entry now", sd.get("at") or "", f"till {_hm_plus(sd['at'], 15)}" if sd.get("at") else "")
        else:
            head = tag(col, "Wait", "forming")
        rows.append(f'<li>{head}<div><b>Second dip</b> (1-min): {escape(sd["text"])}</div></li>')
    for key, tf, mins in (("marubozu_5m", "5-min", 5), ("marubozu_15m", "15-min", 15)):
        m = (setups or {}).get(key)
        if not m:
            continue
        col = "var(--call)" if m["side"] == "BULLISH" else "var(--put)"
        side = "Bullish" if m["side"] == "BULLISH" else "Bearish"
        closed = _hm_plus(m["at"], mins) if m.get("at") else ""
        when = "the last candle" if m["ago"] == 0 else f"{m['ago']} candle{'s' if m['ago'] > 1 else ''} ago"
        rows.append(f'<li>{tag(col, side, closed and f"at {closed}")}'
                    f'<div><b>Marubozu</b> on {tf}, {when} ({escape(m["at"])}–{escape(closed)}): body {m["body_pct"]}% of the candle, '
                    f'{m["size_x"]}× a normal {tf} candle ({fmt(m["low"])} → {fmt(m["high"])}). '
                    f'{"Buyers" if m["side"] == "BULLISH" else "Sellers"} ran it from open to close; the move often carries on. '
                    f'A break back {"below" if m["side"] == "BULLISH" else "above"} {fmt(m["low"] if m["side"] == "BULLISH" else m["high"])} cancels it.</div></li>')
    stamp = f" · as of {asof:%H:%M}" if asof is not None else ""
    if not rows:
        return ('<div class="setups"><div class="mv-head"><b>Setups</b>'
                f'<span>Lead\'s patterns on the index{stamp}</span></div>'
                '<div class="empty-note">No marubozu or second-dip setup right now. They appear here (with a sound '
                'alert) as soon as one forms.</div></div>') if empty_note else ""
    return ('<div class="setups"><div class="mv-head"><b>Setups</b>'
            f'<span>Lead\'s patterns on the index{stamp}</span></div><ul>' + "".join(rows) + "</ul>"
            '<div class="fine">For new entries. A position you already hold follows its own card (its stop / exit), '
            "even when a setup here points the same way.</div></div>")


def market_movers(symbol, m, broad=None, pre=None, bt=None):
    """Pre-open + breadth trend, whole-market advances / declines, then the index's own stocks."""
    pre_html = preopen_line(symbol, pre, bt)
    if not m:
        inner = pre_html + _broad_block(broad)
        return f'<div class="movers">{inner}</div>' if inner else ""
    import movers as mv
    up_w = m["up"] / m["n"] * 100
    dn_w = m["down"] / m["n"] * 100
    word = "weak" if m["up_pct"] < mv.WEAK else "strong" if m["up_pct"] > mv.STRONG else "mixed"
    tone = {"weak": "var(--put)", "strong": "var(--call)", "mixed": "var(--muted)"}[word]

    def row(r):
        col = "var(--call)" if r["chg_pct"] > 0 else "var(--put)"
        return (f'<li><span>{escape(r["symbol"])}</span><b style="color:{col}">'
                f'<i class="arr">{"▲" if r["chg_pct"] > 0 else "▼"} </i>{"+" if r["chg_pct"] > 0 else "−"}{abs(r["chg_pct"]):.2f}%</b></li>')

    gain = "".join(row(r) for r in m["gainers"]) or '<li class="muted">None up</li>'
    lose = "".join(row(r) for r in m["losers"]) or '<li class="muted">None down</li>'
    name = "NIFTY 50" if symbol == "NIFTY" else "BANKNIFTY"
    return html(
        '<div class="movers">',
        pre_html,
        _broad_block(broad),
        f'<div class="mv-head"><b>{name} stocks</b>'
        f'<span>Breadth <b style="color:{tone}">{word}</b></span></div>',
        '<div class="mv-boxes">',
        f'<div class="bx up"><small>Up</small><b>{m["up"]}</b></div>',
        f'<div class="bx down"><small>Down</small><b>{m["down"]}</b></div>',
        f'<div class="bx flat"><small>Unchanged</small><b>{m["flat"]}</b></div>',
        f'<div class="bx tot"><small>Total</small><b>{m["n"]}</b></div>',
        "</div>",
        f'<div class="mv-bar"><i style="width:{up_w:.0f}%;background:var(--call)"></i>'
        f'<i style="width:{100 - up_w - dn_w:.0f}%;background:var(--muted);opacity:.35"></i>'
        f'<i style="width:{dn_w:.0f}%;background:var(--put)"></i></div>',
        '<div class="mv-cols">',
        f'<div><small>Top gainers</small><ul>{gain}</ul></div>',
        f'<div><small>Top losers</small><ul>{lose}</ul></div>',
        "</div>",
        f'<div class="fine">Breadth = how many of the index\'s {m["n"]} stocks are up vs down. '
        "When the index moves one way but most stocks go the other, the move rests on a few heavyweights "
        f'and often fades. Stocks: {escape(m["source"])}.</div>',
        "</div>",
    )


def forecast_card(symbol, fc, status, live=None):
    if not fc:
        st_ = (status or {}).get("state")
        msg = ("Training the forecast model on Groww history. The first run takes a few minutes; "
               "the dashboard keeps working meanwhile." if st_ == "training" else
               f"Forecast not available yet. {escape((status or {}).get('message') or 'It trains automatically on live Groww data.')}")
        return f'<div class="fc"><div class="fc-k">Forecast</div><p class="muted">{msg}</p></div>'

    rep = fc["report"]
    h = rep.get("trade_horizon") or "30"
    hz = rep["horizons"][h]

    neutral = not hz.get("has_edge")

    def bar(p, label):
        if neutral:                # no proven edge: show the number without a direction colour or arrow
            return (f'<div class="fc-row"><span class="fc-l">{label}</span>'
                    f'<span class="fc-p" style="color:var(--muted)">{p * 100:.0f}% up</span>'
                    f'<span class="fc-bar"><b></b></span></div>')
        if abs(p - 0.5) < 0.005:   # exactly even: no arrow, no colour
            return (f'<div class="fc-row"><span class="fc-l">{label}</span>'
                    f'<span class="fc-p" style="color:var(--muted)">50% –</span>'
                    f'<span class="fc-bar"><b></b></span></div>')
        up = p >= 0.5
        pct = p * 100 if up else (1 - p) * 100
        col = "var(--call)" if up else "var(--put)"
        return (f'<div class="fc-row"><span class="fc-l">{label}</span>'
                f'<span class="fc-p" style="color:{col}" title="{"up" if up else "down"}">{pct:.0f}% {"▲" if up else "▼"}</span>'
                f'<span class="fc-bar"><i style="left:50%;width:{abs(p - 0.5) * 100:.1f}%;'
                f'{"" if up else "transform:translateX(-100%);"}background:{col}"></i><b></b></span></div>')

    edge_txt = (
        f"Tested on the last {rep.get('test_days')} days it hadn't seen: when it was {hz['threshold'] * 100:.0f}%+ "
        f"sure, it was right {hz['hit_when_confident'] * 100:.0f}% of the time ({hz['share_confident'] * 100:.0f}% of candles)."
        if hz.get("has_edge") else
        f"No proven direction edge on the last {rep.get('test_days')} unseen days (AUC {rep['up_' + h].get('auc')}; "
        "0.50 is a coin flip), so it doesn't suggest trades."
    )
    live_txt = ""
    if live and live["n"] < 20:
        live_txt = f"Live track record: {live['n']} forecasts scored so far (shown once there are 20)."
    elif live:
        live_txt = f"Live since {escape(live['since'])}: right {live['hit'] * 100:.0f}% of {live['n']} forecasts"
        if live.get("n_confident"):
            live_txt += f", {live['hit_confident'] * 100:.0f}% of {live['n_confident']} confident ones"
        live_txt += "."
    pull = ""
    if rep.get("pullback_edge"):
        pull = (f'<div class="fc-pull">Next 10 min: {fc["drop_10"] * 100:.0f}% chance of a dip, '
                f'{fc["rise_10"] * 100:.0f}% chance of a pop (of half a 5-min range or more).</div>')
    # One plain sentence first
    p30 = fc["up_30"]
    lean = max(p30, 1 - p30)
    way = "rise" if p30 >= 0.5 else "fall"
    if neutral:
        return html(
            '<div class="fc">',
            f'<div class="fc-k"><span class="fc-tag" title="A model estimate of the next 15-30 minutes, not a trade suggestion">Forecast</span>'
            f'{escape(symbol)} <span class="muted">from {escape(fc["asof"][11:16])}</span></div>',
            f'<div class="fc-head">Likely 30-minute move: <b>{fc["q20"]:+.0f}</b> to <b>{fc["q80"]:+.0f}</b> points, '
            f'about {fc["spot"] + fc["q20"]:,.0f} to {fc["spot"] + fc["q80"]:,.0f}.</div>',
            f'<div class="fc-range muted">Direction: none shown. Up/down odds are hidden until the model proves on '
            f'unseen days that it can call it.</div>',
            pull,
            f'<div class="fc-note">{edge_txt} {live_txt}</div>',
            "</div>",
        )
    if not hz.get("has_edge"):
        headline = ""
    elif lean < 0.55:
        headline = f"No clear direction right now: about a coin flip. Expect {fc['q20']:+.0f} to {fc['q80']:+.0f} points in 30 minutes."
    elif lean < (hz.get("threshold") or 0.6):
        headline = f"Slight lean to {way} ({lean * 100:.0f}%), not strong enough to trade."
    else:
        headline = f"{escape(symbol)} is likely to {way} over the next 30 minutes ({lean * 100:.0f}% chance): strong enough to trade."

    return html(
        '<div class="fc">',
        f'<div class="fc-k"><span class="fc-tag" title="A model estimate of the next 15-30 minutes, not a trade suggestion">Forecast</span>'
            f'{escape(symbol)} <span class="muted">from {escape(fc["asof"][11:16])}</span></div>',
        f'<div class="fc-head">{headline}</div>',
        bar(fc["up_15"], "Next 15 min"),
        bar(fc["up_30"], "Next 30 min"),
        f'<div class="fc-range">Likely 30-minute move: <b>{fc["q20"]:+.0f}</b> to <b>{fc["q80"]:+.0f}</b> points '
        f'(middle {fc["q50"]:+.0f}), about {fc["spot"] + fc["q20"]:,.0f} to {fc["spot"] + fc["q80"]:,.0f}.</div>',
        pull,
        f'<div class="fc-note">{edge_txt} {live_txt}</div>',
        "</div>",
    )


def model_report(fc, status):
    rep = (fc or {}).get("report")
    if not rep:
        return f'<p class="muted">{escape((status or {}).get("message") or "No trained model yet.")}</p>'
    rows = []
    names = {"up_15": "Up in 15 min", "up_30": "Up in 30 min", "drop_10": "Dip within 10 min", "rise_10": "Pop within 10 min"}
    for k, name in names.items():
        r = rep.get(k) or {}
        rows.append(f"<tr><td>{name}</td><td>{r.get('accuracy', 0) * 100:.0f}%</td><td>{r.get('auc')}</td>"
                    f"<td>{r.get('auc_low_5pct')}</td><td>{escape(str(r.get('model')))}</td></tr>")
    hz = rep.get("horizons", {})
    return html(
        f'<p>Trained {escape(rep["trained_at"])} on {rep["days"]} days of 5-minute candles '
        f'({escape(rep["first_day"])} to {escape(rep["last_day"])}). Every figure below is from the newest '
        f'{rep.get("test_days")} days, each predicted by models trained only on earlier days.</p>',
        '<table class="events"><tr><td><b>Question</b></td><td><b>Right</b></td><td><b>AUC</b></td>'
        '<td><b>AUC, unlucky case</b></td><td><b>Model</b></td></tr>', "".join(rows), "</table>",
        f'<p class="muted">AUC 0.50 = coin flip; 0.55+ is a useful edge for trading. "Unlucky case" is the '
        f'5th percentile when the test days are resampled; above 0.50 means the edge is unlikely to be luck. '
        f'30-minute range: actual moves fell inside the 20-80% band {rep["range_30"]["inside_20_80"] * 100:.0f}% '
        f'of the time (ideal 60%).</p>',
        "".join(f'<p>{h}-minute trades: {"edge found" if v["has_edge"] else "no proven edge"}'
                + (f", trade at {v['threshold'] * 100:.0f}%+ (right {v['hit_when_confident'] * 100:.0f}% on "
                   f"{v['share_confident'] * 100:.0f}% of candles)" if v.get("threshold") else "") + "</p>"
                for h, v in hz.items()),
        _history_note(rep.get("history"), (fc or {}).get("live_correction")),
        '<p class="muted">Retrains itself every day after the close. Inputs: EMAs, RSI, MACD, ADX, Bollinger, '
        "VWAP, momentum, volatility, yesterday's high / low / open / close, the first 5-minute candle's "
        "high / low / middle, the gap, range used, time of day and weekday"
        + ("; the other index (NIFTY↔BANKNIFTY: its moves and which one is leading)"
           if "other_index" in (rep.get("inputs") or []) else "")
        + ("; India VIX (level, change, vs its 20-day average)" if "vix" in (rep.get("inputs") or []) else "")
        + ".</p>"
        + ("" if "vix" in (rep.get("inputs") or ["vix"]) else
           '<p class="muted">India VIX history couldn\'t be loaded from Groww, so it was left out.</p>'),
    )


def _history_note(h, corr):
    out = ""
    if h:
        sc = h.get("test_auc_30") or {}
        name = {"recent": "the last year only", "all_years": f"all {h.get('years_stored')} years, recent days counting most"}
        out += (f'<p>History: {h.get("years_stored")} years stored. Learning from {name.get(h.get("used"), h.get("used"))} '
                f'tested best on unseen days' + (" (30-min AUC: " + ", ".join(
                    f'{"last year" if k == "recent" else "all years"} {v:.3f}' for k, v in sc.items()) + ")" if sc else "")
                + ".</p>")
    if corr:
        out += "<p>Live check: " + "; ".join(
            f'{h}-min forecasts were {c["factor"] * 100:.0f}% as sure as they should have been over the last '
            f'{c["n"]} scored ones, so the percentages shown are scaled to match' for h, c in corr.items()) + ".</p>"
    else:
        out += ('<p class="muted">Live check: after about 2 weeks of scored forecasts, the percentages will be '
                "scaled to match how often the model was actually right.</p>")
    return out


def full_analysis(overall, timeframes):
    """The rules' full read, compact: key facts in a tight grid, levels in a small table."""
    from html import escape as esc
    word = lambda k: esc(str(overall.get(k, "–")).replace("_", " ").capitalize())
    facts = [
        ("Overall bias", esc(bias_words(overall.get("overall_bias"))[0])),
        ("Weighted score", f"{overall.get('weighted_score', 0):.2f}"),
        ("Market state", word("market_state")),
        ("Trend strength", word("overall_trend_strength")),
        ("Timeframes", word("timeframe_agreement")),
        ("Higher timeframe", word("higher_timeframe_confirmation")),
        ("Structure", word("structure_agreement")),
        ("Momentum", word("momentum_agreement")),
    ]
    grid = "".join(f"<div><small>{k}</small><span>{v}</span></div>" for k, v in facts)
    rows = "".join(
        f"<tr><td>{tf}</td><td>{fmt((timeframes.get(tf) or {}).get('support'))}</td>"
        f"<td>{fmt((timeframes.get(tf) or {}).get('resistance'))}</td></tr>"
        for tf in ("1h", "15m", "5m")
    )
    import re
    tidy = lambda t: re.sub(r"\b[A-Z]+_[A-Z_]+\b|\b[A-Z]{5,}\b", lambda m: m.group(0).replace("_", " ").lower(), str(t))
    ev = "".join(f"<li>{esc(tidy(e))}</li>" for e in overall.get("evidence", []))
    return (
        f'<div class="fa"><div class="fa-grid">{grid}</div>'
        f'<table class="fa-sr"><tr><th>TF</th><th>Support</th><th>Resistance</th></tr>{rows}</table>'
        + (f'<ul class="fa-ev">{ev}</ul>' if ev else "") + "</div>"
    )


INDEX_THEMES = {
    # Commodities: copper (oil, metals); Stocks: orchid (pink-purple). Not green / red (profit / loss) and not NIFTY's blue
    "COMMODITIES": {
        "bg": ("radial-gradient(1100px 560px at 8% -12%, rgba(251, 146, 60, 0.22), transparent 62%),"
               "radial-gradient(900px 520px at 108% 6%, rgba(245, 158, 11, 0.24), transparent 60%),"   # warm glow by the bell
               "radial-gradient(800px 600px at 50% 115%, rgba(194, 65, 12, 0.10), transparent 60%),"
               "linear-gradient(180deg, #1A120C 0%, #110C09 100%)"),
        "accent": "#FB923C", "rgb": "251,146,60",
    },
    "STOCKS": {
        "bg": ("radial-gradient(1100px 560px at 8% -12%, rgba(217, 70, 239, 0.24), transparent 62%),"
               "radial-gradient(900px 520px at 108% 6%, rgba(245, 158, 11, 0.20), transparent 60%),"   # warm glow by the bell
               "radial-gradient(800px 600px at 50% 115%, rgba(192, 38, 211, 0.10), transparent 60%),"
               "linear-gradient(180deg, #1C0F22 0%, #130A18 100%)"),
        "accent": "#E879F9", "rgb": "232,121,249",
    },
    # Green and red are kept for profit / loss only, so neither index uses them for its look
    "NIFTY": {
        "bg": ("radial-gradient(1100px 560px at 8% -12%, rgba(59, 130, 246, 0.26), transparent 62%),"
               "radial-gradient(900px 520px at 108% 6%, rgba(245, 158, 11, 0.18), transparent 60%),"   # warm glow by the bell
               "radial-gradient(800px 600px at 50% 115%, rgba(14, 165, 233, 0.10), transparent 60%),"
               "linear-gradient(180deg, #0D1628 0%, #091120 100%)"),
        "accent": "#60A5FA", "rgb": "96,165,250",
    },
    "BANKNIFTY": {
        "bg": ("radial-gradient(1100px 560px at 8% -12%, rgba(168, 85, 247, 0.26), transparent 62%),"
               "radial-gradient(900px 520px at 108% 6%, rgba(245, 158, 11, 0.20), transparent 60%),"
               "radial-gradient(800px 600px at 50% 115%, rgba(236, 72, 153, 0.10), transparent 60%),"
               "linear-gradient(180deg, #17122A 0%, #0F0B1E 100%)"),
        "accent": "#C084FC", "rgb": "192,132,252",
    },
}


def index_theme(symbol):
    """Each index has its own background, watermark and accent (switch, style tabs, round buttons)."""
    t = INDEX_THEMES.get(symbol) or INDEX_THEMES["NIFTY"]
    a, rgb = t["accent"], t["rgb"]
    css = (
        f".stApp::before {{ content: '{escape(symbol)}'; position: fixed; left: 50%; top: 4.2rem; transform: translateX(-50%);"
        f" font: 800 7.5rem/1 Inter, sans-serif; color: rgba({rgb},.045); letter-spacing: .04em; pointer-events: none;"
        " z-index: 0; white-space: nowrap; }"
        f".stApp {{ background: {t['bg']} !important; background-attachment: fixed !important; --acc-rgb: {rgb}; }}"
        # selected index and selected trade style
        f"[data-testid='stButtonGroup'] button[aria-checked='true'],"
        f"button[kind='segmented_controlActive'] {{ border-color: {a} !important;"
        f" color: {a} !important; background: rgba({rgb},.14) !important; }}"
        # round refresh button and left-pane arrows
        f"[class*='st-key-refresh_btn'] button, [data-testid='stExpandSidebarButton'], [data-testid='stSidebarCollapseButton'] button"
        f" {{ border-color: rgba({rgb},.45) !important;"
        f" background: radial-gradient(circle at 30% 30%, rgba({rgb},.28), rgba({rgb},.06)) !important;"
        f" box-shadow: 0 0 14px rgba({rgb},.18) !important; }}"
        f"[class*='st-key-refresh_btn'] button span, [data-testid='stExpandSidebarButton'] span,"
        f" [data-testid='stSidebarCollapseButton'] button span {{ color: {a} !important; }}"
    )
    return f"<style>{css}</style>"


def reasons(rec):
    groups = [
        ("Why", rec.get("reasons"), "var(--call)"),
        ("Holding back", rec.get("blockers"), "var(--put)"),
        ("Watch out", rec.get("warnings"), "var(--wait)"),
    ]
    blocks = []
    for title, items, colour in groups:
        if not items:
            continue
        lis = "".join(f"<li>{escape(plain(item))}</li>" for item in items)
        blocks.append(f'<section style="--dot:{colour}"><h4>{title}</h4><ul>{lis}</ul></section>')
    return '<div class="reasons">' + "".join(blocks) + "</div>" if blocks else ""


def trend_label(bias, strength=None, adx=None):
    """
    Direction plus how strong the trend is, e.g. "Bullish, weak trend".
    The bias alone ("strongly bullish") reflects how many indicators agree on
    the direction, which can lag; ADX / trend strength says whether the move
    is actually strong right now.
    """
    bias = str(bias or "NEUTRAL")
    direction = "Bullish" if "BULL" in bias else "Bearish" if "BEAR" in bias else "Neutral"
    tone = "var(--call)" if direction == "Bullish" else "var(--put)" if direction == "Bearish" else "var(--muted)"

    strength = str(strength or "").upper()
    if not strength and isinstance(adx, (int, float)):
        strength = "STRONG" if adx >= 25 else "MODERATE" if adx >= 18 else "WEAK"

    if direction == "Neutral":
        return "Neutral, no clear trend", tone, False
    suffix = {"STRONG": "strong trend", "MODERATE": "trend building", "WEAK": "weak trend"}.get(strength)
    return (f"{direction}, {suffix}" if suffix else direction), tone, strength == "WEAK"


def timeframe_tiles(timeframes):
    names = {"1h": "1 hour", "15m": "15 min", "5m": "5 min"}
    tiles = []
    for key in ["1h", "15m", "5m"]:
        tf = timeframes.get(key) or {}
        words, tone, weak = trend_label(tf.get("bias"), tf.get("trend_strength"), tf.get("adx"))
        tiles.append(html(
            f'<div class="tf{" weak" if weak else ""}" style="--tone:{tone}">',
            f"<small>{names[key]}</small>",
            f'<div class="bias">{escape(words)}</div>',
            f'<div class="nums">RSI <b>{fmt(tf.get("rsi"), 0)}</b>&nbsp; ADX <b>{fmt(tf.get("adx"), 0)}</b></div>',
            "</div>",
        ))
    return '<div class="tfs">' + "".join(tiles) + "</div>"


def day_trend(symbol, overall, stats, timeframes, long_term=None):
    """The bigger picture for the rest of the session (the 1h-weighted read)."""

    words, tone, _ = trend_label(overall.get("overall_bias"), overall.get("overall_trend_strength"))
    state = plain(overall.get("market_state", "")).replace(" / ", ", ")

    facts = []
    if stats:
        if stats.get("change_pct") is not None:
            facts.append(f"Today <b>{stats['change_pct']:+.2f}%</b>")
        facts.append(f"Open <b>{fmt(stats['open'])}</b>")
        facts.append(f"High <b>{fmt(stats['high'])}</b>")
        facts.append(f"Low <b>{fmt(stats['low'])}</b>")

    tf1h, tf15 = timeframes.get("1h") or {}, timeframes.get("15m") or {}
    sup = tf1h.get("support") or tf15.get("support")
    res = tf1h.get("resistance") or tf15.get("resistance")
    if sup:
        facts.append(f"Support <b>{fmt(sup)}</b>")
    if res:
        facts.append(f"Resistance <b>{fmt(res)}</b>")

    return html(
        f'<div class="daytrend" style="--tone:{tone}">',
        '<span class="label">Day trend</span>',
        f'<span class="bias">{escape(words)}</span>',
        f'<div class="facts">{"".join(f"<span>{f}</span>" for f in facts)}</div>',
        f'<div class="note">{escape(symbol)} is {escape(state)} on the 1-hour-weighted view. This is the current trend, not a forecast; it can turn during the day.</div>',
        long_term_block(long_term),
        "</div>",
    )


def long_term_block(lt):
    """Bigger picture from about a year of daily candles."""

    if not lt:
        return ""

    tone = {"Uptrend": "var(--call)", "Downtrend": "var(--put)"}.get(lt["trend"], "var(--muted)")
    rets = "".join(
        f"<span>{k} <b style=\"color:{'var(--call)' if v >= 0 else 'var(--put)'}\">{v:+.1f}%</b></span>"
        for k, v in (lt.get("returns_pct") or {}).items() if v is not None
    )
    facts = []
    if lt.get("high_52w"):
        facts.append(f"52-week high <b>{fmt(lt['high_52w'])}</b> ({lt['from_high_52w_pct']:+.1f}%)")
        facts.append(f"low <b>{fmt(lt['low_52w'])}</b>")
    if lt.get("avg_daily_range"):
        used = f", today {fmt(lt['today_range'], 0)} so far ({lt['range_used_pct']}% used)" if lt.get("range_used_pct") is not None else ""
        facts.append(f"Typical day <b>{fmt(lt['avg_daily_range'], 0)} pts</b>{used}")

    detail = f" ({escape(lt['trend_detail'])})" if lt.get("trend_detail") else ""
    return html(
        '<div class="lt">',
        f'<span class="label">Long term, last {lt["days_of_history"]} trading days</span>',
        f'<span class="lt-trend" style="color:{tone}">{escape(lt["trend"])}</span><span class="lt-detail">{detail}</span>',
        f'<div class="facts">{rets}</div>',
        f'<div class="facts">{"".join(f"<span>{f}</span>" for f in facts)}</div>',
        "</div>",
    )


def levels_card(symbol, watch):
    """'If it crosses X, then...' for the nearest levels above and below."""

    if not watch or (not watch["above"] and not watch["below"]):
        return ""

    rows = []
    for key, word, tone, arrow, side in [
        ("above", "above", "var(--call)", "▲", "calls"),
        ("below", "below", "var(--put)", "▼", "puts"),
    ]:
        levels = watch[key]
        if not levels:
            continue
        name, level = levels[0]
        targets = levels[1:]
        if targets:
            then = "Targets: " + ", ".join(
                f"T{i} <b>{fmt(v)}</b> ({escape(n)})" for i, (n, v) in enumerate(targets, 1)
            ) + "."
        else:
            then = "No further level nearby, so no clear target; trail your stop if it runs."
        back = "below" if key == "above" else "above"
        verb = "moves" if key == "above" else "breaks"
        rows.append(html(
            f'<div class="row" style="--tone:{tone}">',
            f'<span class="arrow">{arrow}</span>',
            f'<span class="what">If {escape(symbol)} {verb} <b>{word} {fmt(level)}</b> ({escape(name)}), '
            f"the pressure turns {'up' if key == 'above' else 'down'} and {side} are favoured.</span>",
            f'<span class="then">{then} Stop idea: back {back} {fmt(level)}.</span>',
            "</div>",
        ))

    return html(
        '<div class="watch">',
        f'<h4>Levels to watch (now {fmt(watch["price"])})</h4>',
        "".join(rows),
        '<p class="note">Levels from today\'s high, low and average, yesterday\'s close and 5m / 15m / 1h support and resistance. '
        "Prices often pause or reverse at these; a clean break with follow-through is what matters. Not a forecast.</p>",
        "</div>",
    )


# ============================================================
# ALERTS (sound, vibration, notification)
# ============================================================

ALERT_JS = """
<script>
(() => {
  const msg = %s;
  let pref = {};
  try { pref = JSON.parse(localStorage.getItem("tradingAlerts") || "{}"); } catch (e) {}
  const soundOn = pref.sound !== false, notifyOn = pref.notify !== false;
  if (soundOn) try {
    const C = window.AudioContext || window.webkitAudioContext;
    const ctx = window.__tradingAudio || (window.__tradingAudio = new C());
    ctx.resume();
    const beep = (freq, at) => {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.type = "sine"; o.frequency.value = freq;
      o.connect(g); g.connect(ctx.destination);
      const t = ctx.currentTime + at;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.35, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.28);
      o.start(t); o.stop(t + 0.3);
    };
    // Commodities / Stocks: a soft bell-like chime (triangle wave, longer ring), unlike the index beeps
    const chime = (freq, at) => {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.type = "triangle"; o.frequency.value = freq;
      o.connect(g); g.connect(ctx.destination);
      const t = ctx.currentTime + at;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.45, t + 0.01);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.7);
      o.start(t); o.stop(t + 0.72);
    };
    %s
  } catch (e) {}
  try { if (soundOn && navigator.vibrate) navigator.vibrate(%s); } catch (e) {}
  try {
    if (notifyOn && msg && window.Notification && Notification.permission === "granted") {
      new Notification("Trading", { body: msg, icon: "app/static/apple-touch-icon.png", tag: "trading-alert" });
    }
  } catch (e) {}
})();
</script>
"""

URGENT_BEEPS = "beep(880, 0); beep(660, 0.32); beep(880, 0.64);"
INFO_BEEPS = "beep(740, 0); beep(988, 0.3);"
# Commodities and Stocks share their own sound: a rising three-note chime (C, E, G)
SECTION_CHIME = "chime(1047, 0); chime(1319, 0.14); chime(1568, 0.28);"


def alert_script(message, urgent=True, nonce="", sound=None):
    """Plays a beep (3 tones if urgent), vibrates on phones, and shows a
    desktop notification if allowed. `nonce` makes each alert re-run."""
    import json

    return ALERT_JS % (
        json.dumps(message),
        sound or (URGENT_BEEPS if urgent else INFO_BEEPS),
        "[250, 120, 250, 120, 250]" if urgent else "[150]",
    ) + f"<!-- {escape(str(nonce))} -->"


# Sound and notifications are ON by default. Browsers only allow sound (and the notification
# question) after the person has clicked or tapped the page once, so the first click anywhere
# switches them on; nothing to press. The switches in the left pane are remembered per browser.
ALERTS_UNLOCK = """<span class="css-only"></span>
<script>
(() => {
  if (window.__tradingUnlock) return;
  window.__tradingUnlock = true;
  const pref = () => { try { return JSON.parse(localStorage.getItem("tradingAlerts") || "{}"); } catch (e) { return {}; } };
  const unlock = async () => {
    const p = pref();
    try {
      if (p.sound !== false) {
        const C = window.AudioContext || window.webkitAudioContext;
        const ctx = window.__tradingAudio || (window.__tradingAudio = new C());
        await ctx.resume();
      }
    } catch (e) {}
    try {
      if (p.notify !== false && window.Notification && Notification.permission === "default") {
        await Notification.requestPermission();
      }
    } catch (e) {}
    if (window.__tradingAlertsShow) window.__tradingAlertsShow();
    const ok = window.__tradingAudio && window.__tradingAudio.state === "running";
    if (ok) { document.removeEventListener("pointerdown", unlock, true); document.removeEventListener("keydown", unlock, true); }
  };
  document.addEventListener("pointerdown", unlock, true);
  document.addEventListener("keydown", unlock, true);
})();
</script>
"""

ALERTS_PANEL = """
<div id="alerts-panel" style="font:0.86rem Inter,system-ui,sans-serif;color:#EAF0F8">
  <label style="display:flex;gap:8px;align-items:center;margin:4px 0;cursor:pointer">
    <input type="checkbox" id="al-sound" checked style="accent-color:#60A5FA;width:16px;height:16px"> Sound alerts
  </label>
  <label style="display:flex;gap:8px;align-items:center;margin:4px 0;cursor:pointer">
    <input type="checkbox" id="al-notify" checked style="accent-color:#60A5FA;width:16px;height:16px"> Notifications
  </label>
  <div style="display:flex;gap:8px;align-items:center;margin-top:6px">
    <button id="al-test" style="font:600 0.8rem Inter,system-ui,sans-serif;padding:6px 12px;border-radius:9px;
      border:1px solid rgba(148,170,210,.3);background:rgba(22,35,58,.8);color:#EAF0F8;cursor:pointer">Test sound</button>
  </div>
  <div id="al-state" style="font-size:0.78rem;color:#93A4BE;margin-top:6px;line-height:1.45"></div>
</div>
<script>
(() => {
  const $ = (id) => document.getElementById(id);
  const box = $("alerts-panel");
  if (!box || box.dataset.ready) return;
  box.dataset.ready = "1";
  const load = () => { try { return JSON.parse(localStorage.getItem("tradingAlerts") || "{}"); } catch (e) { return {}; } };
  const save = (p) => { try { localStorage.setItem("tradingAlerts", JSON.stringify(p)); } catch (e) {} };
  const p = load();
  $("al-sound").checked = p.sound !== false;
  $("al-notify").checked = p.notify !== false;
  const show = () => {
    const q = load(), parts = [];
    const audio = window.__tradingAudio && window.__tradingAudio.state === "running";
    if (q.sound === false) parts.push("Sound off.");
    else parts.push(audio ? "Sound on." : "Sound turns on at your first click or tap on the page (a browser rule).");
    if (q.notify === false) parts.push("Notifications off.");
    else if (!window.Notification) parts.push("Notifications aren't available on this connection.");
    else if (Notification.permission === "granted") parts.push("Notifications on.");
    else if (Notification.permission === "denied") parts.push("Notifications are blocked in this browser's site settings.");
    else parts.push("The browser will ask about notifications at your first click.");
    $("al-state").textContent = parts.join(" ");
  };
  window.__tradingAlertsShow = show;
  $("al-sound").addEventListener("change", (e) => { const q = load(); q.sound = e.target.checked; save(q); show(); });
  $("al-notify").addEventListener("change", async (e) => {
    const q = load(); q.notify = e.target.checked; save(q);
    try { if (q.notify && window.Notification && Notification.permission === "default") await Notification.requestPermission(); } catch (err) {}
    show();
  });
  $("al-test").addEventListener("click", async () => {
    try {
      const C = window.AudioContext || window.webkitAudioContext;
      const ctx = window.__tradingAudio || (window.__tradingAudio = new C());
      await ctx.resume();
      [[880, 0], [660, 0.32], [880, 0.64]].forEach(([f, at]) => {
        const o = ctx.createOscillator(), g = ctx.createGain();
        o.frequency.value = f; o.connect(g); g.connect(ctx.destination);
        const t = ctx.currentTime + at;
        g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.3, t + 0.02);
        g.gain.exponentialRampToValueAtTime(0.0001, t + 0.28); o.start(t); o.stop(t + 0.3);
      });
    } catch (e) {}
    try { if (navigator.vibrate) navigator.vibrate([150]); } catch (e) {}
    show();
  });
  show();
  setInterval(show, 3000);
})();
</script>
"""


VERDICT_HELP = {
    "EXIT_BY_CLOSE": "Near expiry: carrying it overnight would lose most of its value to time. Hold only until the cut-off.",
    "HOLD": "Signals still support this position. Keep it, with the stop in place.",
    "WATCH": "Some signals are turning against it. Not an exit yet: keep the stop tight and look again soon.",
    "CONSIDER_EXIT": "No stop hit, but the odds now favour getting out: holding is expected to lose more than exiting.",
    "MOSTLY_LOST": "Down 85% or more: little is left to protect. Exit or hold is your choice; the card shows both sides.",
    "EXIT": "A stop is hit or a signal has flipped against it: exit.",
    "BOOK_PROFIT": "In profit and the odds no longer pay for holding: book most of it.",
    "TIGHTEN": "In profit: take a little off and keep the rest with the trailing exit.",
}

# One short line shown in small italics under the badge
VERDICT_SHORT = {
    "EXIT_BY_CLOSE": "Don't carry overnight; out by the cut-off",
    "HOLD": "All fine, keep it",
    "WATCH": "Signs turning; keep the stop tight",
    "CONSIDER_EXIT": "Trade isn't working; think about getting out",
    "MOSTLY_LOST": "Little left to protect; exit or hold",
    "EXIT": "Stop hit or signal flipped; exit",
    "BOOK_PROFIT": "Warning signs; sell some or all",
    "TIGHTEN": "In profit, one caution; raise your stop-loss",
}

VERDICT_STYLE = {
    "EXIT_BY_CLOSE": ("Exit by 15:15", "var(--wait)"),
    "HOLD": ("Hold", "var(--call)"),
    "WATCH": ("Caution", "var(--wait)"),
    "CONSIDER_EXIT": ("Consider exit", "var(--wait)"),
    "MOSTLY_LOST": ("Your choice", "var(--put)"),
    "EXIT": ("Exit", "var(--put)"),
    "BOOK_PROFIT": ("Book profit", "#F5C451"),
    "TIGHTEN": ("Tighten", "var(--wait)"),
}


def short_exit(text):
    """First sentence of the exit advice, without the bracketed reasoning."""
    t = str(text).strip()
    # drop every bracketed part, nested ones included ("... (keeps the share the odds justify (Kelly +0.2)).")
    out, depth = [], 0
    for ch in t:
        if ch == "(":
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
        elif not depth:
            out.append(ch)
    t = " ".join("".join(out).split()).replace(" .", ".").replace(" ,", ",")
    return t if len(t) <= 110 else t[:107].rsplit(" ", 1)[0] + "…"


def positions_cards(symbol, positions, error=None, as_list=False, exit_room=(), details_out=None):
    """One card per open position on this index, with its exit plan.
    as_list: return [(position, html)] so the page can put each card's Exit button inside it.
    exit_room: trading symbols whose card leaves space at the bottom for that button.
    details_out: a dict; when given, cards show only the action and key numbers, and the full plan
    for each position is put in details_out[trading_symbol] for a 'Details' drop-down."""

    if error:
        return f'<p class="asof">Couldn\'t read your positions: {escape(str(error))}</p>'
    if not positions:
        return ""

    cards = ['<div class="section-title">Your open positions</div>']
    pairs = []
    for p in positions:
        def total(price, label, p=p):
            """Price x quantity, e.g. 'invested ₹3,611' under the buy price."""
            if not isinstance(price, (int, float)) or not p.get("quantity"):
                return ""
            return f'<br><small class="net">{label} ₹{abs(price * p["quantity"]):,.0f}</small>'

        vkey = p["verdict"]
        if vkey in ("HOLD", "WATCH", "TIGHTEN") and (p.get("exit_pct") or 0) >= 100:
            vkey = "CONSIDER_EXIT"        # "Hold" / "Caution" next to "Sell 1 of 1 lot" read like a contradiction
        word, tone = VERDICT_STYLE.get(vkey, ("Hold", "var(--muted)"))
        vhelp = VERDICT_HELP.get(vkey, "")
        name = f"{p['strike']:.0f} {p['side']}" if p.get("strike") else p["trading_symbol"]
        exp = f"expires {short_date(p['expiry'])}, " if p.get("expiry") else ""
        pnl = p.get("pnl")
        pnl_html = "–"
        if isinstance(pnl, (int, float)):
            colour = "var(--call)" if pnl >= 0 else "var(--put)"
            pnl_html = f'<span style="color:{colour}">{"+" if pnl >= 0 else "−"}₹{abs(pnl):,.0f} ({p["pnl_pct"]:+.1f}%)</span>'
            net = p.get("net_pnl")
            if isinstance(net, (int, float)):
                pnl_html += (f'<br><small class="net">after charges ≈ {"+" if net >= 0 else "−"}₹{abs(net):,.0f}</small>')

        plan = []
        if p.get("stop"):
            s = p["stop"]
            word_dir = "below" if p["side"] == "CE" else "above"
            loss = p.get("loss_at_stop")
            loss_txt = (f" Most you'd lose: about <b>{'+' if loss >= 0 else '−'}₹{abs(loss):,.0f}</b> after charges"
                        + (f" (the 30% limit at ₹{fmt(p['premium_stop'])} comes first)" if p.get("loss_capped") else "")
                        + "." if isinstance(loss, (int, float)) else "")
            if p.get("stop_hit"):
                fs = p.get("fresh_stop")
                again = (f" If you still want to hold, the new stop is {word_dir} <b>{fmt(fs['level'])}</b> "
                         f"({escape(fs['name'])}"
                         + (f", premium about ₹{p['fresh_premium']:,.2f}" if p.get("fresh_premium") else "") + ")."
                         if fs and fs["level"] != s["level"] else "")
                plan.append(f'<b style="color:var(--put)">Stop hit:</b> {escape(symbol)} went {word_dir} '
                            f"<b>{fmt(s['level'])}</b> ({escape(s['name'])}). Exit.{again}{loss_txt if again else ''}")
            else:
                extra = f" (premium about ₹{p['premium_at_stop']:,.2f} there)" if p.get("premium_at_stop") else ""
                plan.append(f"<b>Stop-loss:</b> exit if {escape(symbol)} goes {word_dir} <b>{fmt(s['level'])}</b> "
                            f"({escape(s['name'])}){extra}.{loss_txt}")
        if p.get("target"):
            t = p["target"]
            word_dir = "above" if p["side"] == "CE" else "below"
            plan.append(f"<b>Target:</b> {escape(symbol)} {word_dir} <b>{fmt(t['level'])}</b> ({escape(t['name'])}).")
        if p.get("exit_text"):
            plan.insert(0, f'<b style="color:{tone}">Suggested exit:</b> {escape(p["exit_text"])}')
        hv = p.get("hold_value")
        if hv:
            plan.append(
                f"<b>Odds of holding (next 30 min, per lot):</b> about {hv['p'] * 100:.0f}% chance of "
                f"+₹{hv['up']:,.0f} vs −₹{hv['down']:,.0f} to your exit, time decay −₹{hv['decay']:,.0f} "
                f"→ worth <b>{'+' if hv['ev'] >= 0 else '−'}₹{abs(hv['ev']):,.0f}</b> a lot "
                f"(Kelly {hv['kelly']:+.2f}). <span class=\"muted\">Chance is an estimate; {escape(hv['p_source'])}.</span>"
            )
        if p.get("peak") and p.get("peak_pct", 0) > 0:
            plan.append(f"<b>Best so far:</b> ₹{fmt(p['peak'])} ({p['peak_pct']:+.1f}%) at {escape(str(p.get('peak_at') or ''))}.")
        if p.get("trail"):
            plan.append(f"<b>Trailing exit:</b> book if the premium falls to <b>₹{fmt(p['trail'])}</b> "
                        f"(keeps {p['trail_keep_pct']}% of the best profit).")
        if p.get("premium_stop") and not p.get("trail"):
            passed = isinstance(p.get("ltp"), (int, float)) and p["ltp"] <= p["premium_stop"]
            plan.append(f"<b>Premium stop-loss:</b> exit if the premium falls to <b>₹{fmt(p['premium_stop'])}</b> "
                        f"({config_pct()}% below your buy price)" + (" — <b>already passed</b>." if passed else "."))

        prot, sug = p.get("protection"), p.get("prot_suggest")
        if prot:
            bits = f"stop ₹{fmt(prot['stop'])}" + (f", target ₹{fmt(prot['target'])}" if prot.get("target") else "")
            plan.insert(0, f'<span class="guard on">🛡 <b>Stop-loss at Groww:</b> {bits} '
                           f'({escape(str(prot["kind"]))}{", set in the Groww app" if prot.get("external") else ""}, '
                           f'{prot.get("quantity")} qty)'
                           f'{" · trailing" if prot.get("trailing") else ""}. It fires even if this page is closed.</span>')
        elif sug and not sug.get("stop") and p["trading_symbol"] in exit_room:
            plan.insert(0, f'<span class="guard off"><b>No stop-loss to place.</b> {escape(sug["note"].strip())}</span>')
        elif sug and p["trading_symbol"] in exit_room:
            plan.insert(0, f'<span class="guard off"><b>No stop-loss at Groww yet.</b> Suggested ₹{fmt(sug["stop"])} '
                           f'({escape(sug["why"])}).'
                           + (f' {escape(sug["note"])}' if sug.get("note") else
                              ' This page checks every few seconds only while it is open; '
                              'an order at Groww protects you even when it isn\'t.') + '</span>')

        notes = "".join(f"<li>{escape(plain(n))}</li>" for n in p.get("notes") or []
                        if not (p.get("stop_hit") and str(n).startswith("Stop hit")))
        room = " has-exit" if p["trading_symbol"] in exit_room else ""

        # ---- the short version: one action line + key-number chips; everything else goes to Details ----
        key = []
        side_word = "below" if p["side"] == "CE" else "above"
        if vkey == "MOSTLY_LOST":
            ml = p.get("mostly_lost") or {}
            key.append(f'<div class="act"><b style="color:var(--put)">Mostly lost:</b> ₹{ml.get("left", 0):,.0f} left '
                       f'(≈ ₹{max(ml.get("net", 0), 0):,.0f} after exit charges). Exit gets that back; holding risks only '
                       "that much for a small chance of a big move your way.</div>")
        elif p.get("stop_hit"):
            key.append(f'<div class="act" style="color:var(--put)"><b>Stop hit:</b> {escape(symbol)} went {side_word} '
                       f'{fmt(p["stop"]["level"])}. Exit.</div>')
        elif p.get("exit_text"):
            key.append(f'<div class="act"><b style="color:{tone}">{word}:</b> {escape(short_exit(p["exit_text"]))}</div>')
        elif p.get("signal_gone"):
            g = p["signal_gone"]
            key.append(f'<div class="act"><b style="color:var(--wait)">Consider exiting:</b> the {escape(g["name"])} signal '
                       f'you bought on (since {escape(g["since"])}) now says No new trade. If you keep it, tighten the '
                       "stop: the reason for the trade has gone, even though the stop isn't hit.</div>")
        elif vkey == "WATCH" and p.get("notes"):
            key.append(f'<div class="act"><b style="color:{tone}">{word}:</b> '
                       f'{escape(short_exit(plain(p["notes"][0])))} Not an exit yet; keep the stop in place.</div>')
        dn = _decay_note(p)
        if dn:
            key.append(f'<div class="act" style="color:var(--wait)"><b>Time decay:</b> {escape(dn)}</div>')
        if p.get("add"):
            a = p["add"]
            key.append(f'<div class="act add-line"><b style="color:var(--call)">Add 1 lot?</b> {escape(a["why"])}. '
                       f'≈ ₹{a["cost"]:,.0f}; then move the stop to ₹{fmt(a["stop"])} (new average) so the whole '
                       "position can't end in a loss.</div>")
        chips = []
        if p.get("stop") and not p.get("stop_hit"):
            prem = _prem_vs_buy(p.get("premium_at_stop"), p.get("avg_price"))
            if p.get("premium_stop") and p.get("premium_stop_pct"):
                prem += (f'<span class="sub">or premium ₹{fmt(p["premium_stop"])} (−{p["premium_stop_pct"]}%'
                         + (f', {escape(p["premium_stop_why"])}' if p.get("premium_stop_why") else "")
                         + "), whichever first</span>")
            chips.append(f'<span class="chip bad"><small>Stop</small>{escape(symbol)} {"<" if p["side"] == "CE" else ">"} '
                         f'{fmt(p["stop"]["level"])}{prem}</span>')
        if p.get("target"):
            chips.append(f'<span class="chip good"><small>Target</small>{escape(symbol)} {">" if p["side"] == "CE" else "<"} '
                         f'{fmt(p["target"]["level"])}{_prem_vs_buy(p.get("premium_at_target"), p.get("avg_price"))}</span>')
        if p.get("trail"):
            chips.append(f'<span class="chip"><small>Trailing exit</small>₹{fmt(p["trail"])}</span>')
        loss = p.get("loss_at_stop")
        if isinstance(loss, (int, float)) and not p.get("stop_hit"):
            chips.append(f'<span class="chip"><small>Max loss</small>{"+" if loss >= 0 else "−"}₹{abs(loss):,.0f}</span>')
        if prot:
            chips.append(f'<span class="chip on full"><small>Groww stop-loss</small>🛡 ₹{fmt(prot["stop"])}'
                         f'{" · trailing" if prot.get("trailing") else ""}'
                         f'{" · set in Groww app" if prot.get("external") else ""}</span>')
        elif p["trading_symbol"] in exit_room:
            chips.append('<span class="chip off full"><small>Groww stop-loss</small>not placed</span>')
        if chips:
            key.append('<div class="chips">' + "".join(chips) + "</div>")

        cards.append(html(
            (f'<style>.st-key-posbtns_{p["trading_symbol"]} {{ border-left-color: {tone} !important; }}</style>'
             if room else ""),
            f'<div class="pos{room}" style="--tone:{tone}">',
            f'<div class="head"><span class="name">{escape(name)}</span><span class="vbox"><span class="verdict" title="{escape(vhelp)}">{word}</span>'
            f'<em class="vmean">{escape(VERDICT_SHORT.get(vkey, ""))}</em></span></div>',
            f'<div class="meta">{exp}{escape(str(p.get("product") or ""))} {escape(p["trading_symbol"])}</div>',
            '<div class="row">',
            f'<div><small>Quantity</small><strong>{p["quantity"]:,.0f}</strong></div>',
            f'<div><small>Your price</small><strong>₹{fmt(p.get("avg_price"))}</strong>{total(p.get("avg_price"), "invested")}</div>',
            f'<div><small>Now</small><strong>₹{fmt(p.get("ltp"))}</strong>{total(p.get("ltp"), "worth now")}</div>',
            f'<div><small>P&amp;L</small><strong>{pnl_html}</strong></div>',
            "</div>",
            "".join(key) if (details_out is not None) else "".join(f'<div class="plan">{x}</div>' for x in plan),
            "" if details_out is not None else (f"<ul>{notes}</ul>" if notes else ""),
            "</div>",
        ))
        if details_out is not None:
            details_out[p["trading_symbol"]] = (
                '<div class="pos-details">' + "".join(f'<div class="plan">{x}</div>' for x in plan)
                + (f"<ul>{notes}</ul>" if notes else "") + "</div>")
        pairs.append((p, cards[-1]))
    if as_list:
        return pairs
    return "".join(cards)


def config_pct():
    import config
    return config.POSITION_PREMIUM_STOP_PCT


# Quiet connector between "Full analysis" and its AI explanation: a hairline through a small chevron disc
AI_LINK_ARROW = """
<div class="ai-link" title="The AI explains the Full analysis in simple words">
  <span class="disc"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg></span>
</div>
"""

CSS += """
<style>
.ai-link { position: relative; height: 46px; display: flex; align-items: center; justify-content: center; }
.ai-link::before { content: ""; position: absolute; left: -10px; right: -10px; top: 50%; height: 1px;
  background: linear-gradient(90deg, rgba(148,163,184,.15), rgba(96,165,250,.55), rgba(148,163,184,.15)); }
.ai-link .disc { position: relative; width: 28px; height: 28px; border-radius: 50%; display: grid; place-items: center;
  background: var(--panel, #111a30); border: 1px solid rgba(96,165,250,.5); box-shadow: 0 0 0 4px rgba(96,165,250,.06); }
.ai-link svg { width: 15px; height: 15px; fill: none; stroke: #93C5FD; stroke-width: 2.4; stroke-linecap: round; stroke-linejoin: round; }
@media (max-width: 640px) { .ai-link { transform: rotate(90deg); width: 46px; margin: 0 auto; } }
</style>
"""


def forecast_trade_head(rec):
    """Banner over the forecast's own trade (only shown when the model clears its confidence bar)."""
    call = rec.get("action") == "BUY_CALL"
    tone = "var(--call)" if call else "var(--put)"
    hold = rec.get("hold") if isinstance(rec.get("hold"), str) else "up to 30 minutes"
    return (f'<div class="fc-trade" style="--tone:{tone}"><b>Forecast trade: {"Buy call" if call else "Buy put"}</b>'
            f'<span>The model cleared its confidence bar'
            + f" · hold {escape(hold)}" + "</span></div>"
            "<style>.fc-trade { display:flex; justify-content:space-between; flex-wrap:wrap; gap:.3rem .8rem; "
            "align-items:baseline; padding:12px 16px; margin:.2rem 0 .4rem; border-radius:14px; "
            "border:1px solid color-mix(in srgb, var(--tone) 45%, transparent); "
            "background:color-mix(in srgb, var(--tone) 9%, transparent); }"
            ".fc-trade b { color:var(--tone); font-size:1.05rem; } .fc-trade span { color:var(--muted); font-size:.86rem; }</style>")


# Keeps the page where it is when a tab (NIFTY / BANKNIFTY, Forecast / Scalp / ...) is clicked:
# the tab's content is rebuilt, and while it is, the browser can jump the page. For 2.5 s after
# the click the scroll position is held, unless you scroll yourself.
CSS_ONLY = '<span class="css-only"></span>'

# After the dashboard restarts (the shortcut, an update), a tab that was already open reconnects with
# leftovers of the old run, which showed a white page or misplaced cards. Each server start has its own
# id: a tab that saw a different one reloads itself once, cleanly.
RELOAD_ON_RESTART = """<span class="css-only"></span>
<script>
(() => {
  const id = "BOOT_ID";
  if (window.__trBoot && window.__trBoot !== id) { location.reload(); return; }
  window.__trBoot = id;
})();
</script>"""

SCROLL_KEEP = """<span class="css-only"></span>
<script>
(() => {
  // Index F&O / Commodities / Stocks: hide the old page the moment a tab is clicked, until the new one is drawn
  if (window.__trSwitch) return;
  window.__trSwitch = true;
  document.addEventListener("pointerdown", (e) => {
    const sec = e.target.closest && e.target.closest(".st-key-section button");
    const idx = e.target.closest && e.target.closest(".st-key-index_pick button");
    const b = sec || idx;
    if (!b || b.getAttribute("kind") === "segmented_controlActive" || b.getAttribute("aria-checked") === "true") return;
    const group = sec ? ".st-key-section button" : ".st-key-index_pick button";
    const cls = sec ? "tr-switching" : "tr-idx-switching";
    const want = b.innerText.trim(), t0 = performance.now();
    document.body.classList.add(cls);
    const done = () => {
      const on = [...document.querySelectorAll(group)].find(x =>
        x.getAttribute("aria-checked") === "true" || x.getAttribute("kind") === "segmented_controlActive");
      const ready = on && on.innerText.trim() === want && !document.querySelector('[data-stale="true"]');
      if ((ready && performance.now() - t0 > 300) || performance.now() - t0 > 10000) {
        document.body.classList.remove(cls);
      } else { setTimeout(done, 150); }
    };
    setTimeout(done, 300);
  }, true);
})();
</script>
<script>
(() => {
  if (window.__tradingScrollKeep) return;
  window.__tradingScrollKeep = true;
  const scroller = () => document.querySelector('[data-testid="stMain"]') || document.scrollingElement;
  const TABS = '.st-key-trade_style, .st-key-index_pick, [data-testid="stButtonGroup"]';
  let hold = null;
  const stop = () => { hold = null; };
  ["wheel", "touchmove", "keydown"].forEach(ev => document.addEventListener(ev, stop, {capture: true, passive: true}));
  document.addEventListener("pointerdown", (e) => {
    if (!e.target.closest || !e.target.closest(TABS)) return;
    const el = scroller();
    if (!el) return;
    hold = {el, top: el.scrollTop, until: performance.now() + 2500};
    const tick = () => {
      if (!hold || performance.now() > hold.until) { hold = null; return; }
      if (Math.abs(hold.el.scrollTop - hold.top) > 4) hold.el.scrollTop = hold.top;
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }, true);
})();
</script>
"""


_MONTHS = {"JAN": "Jan", "FEB": "Feb", "MAR": "Mar", "APR": "Apr", "MAY": "May", "JUN": "Jun", "JUL": "Jul",
           "AUG": "Aug", "SEP": "Sep", "OCT": "Oct", "NOV": "Nov", "DEC": "Dec"}
_WEEK_MONTH = {"1": "Jan", "2": "Feb", "3": "Mar", "4": "Apr", "5": "May", "6": "Jun", "7": "Jul", "8": "Aug",
               "9": "Sep", "O": "Oct", "N": "Nov", "D": "Dec"}


def contract_name(sym):
    """'SENSEX26D2483900CE' -> 'SENSEX 24 Dec 83900 CE'; 'BANKNIFTY26DEC66300CE' -> 'BANKNIFTY Dec 66300 CE'."""
    import re
    m = re.match(r"^([A-Z]+?)(\d{2})(?:([A-Z]{3})|([1-9OND])(\d{2}))(\d+(?:\.\d+)?)(CE|PE)$", str(sym))
    if not m:
        return str(sym)
    u, _, mon, wk_m, wk_d, strike, side = m.groups()
    when = _MONTHS.get(mon, mon) if mon else f"{int(wk_d)} {_WEEK_MONTH.get(wk_m, wk_m)}"
    return f"{u} {when} {strike} {side}"


def _decay_note(p):
    """Near expiry: what holding a bought option to the next session costs if the index stays put."""
    try:
        import decay
        from data_provider import now_ist
        if (p.get("quantity") or 0) <= 0:
            return ""
        o = decay.overnight(p.get("ltp"), p.get("spot"), float(p.get("strike") or 0), p.get("expiry"), p.get("side"), now_ist())
        return decay.warning(o, "call" if p.get("side") == "CE" else "put")
    except Exception:
        return ""


# The refresh button's arrow goes round while a read is running (KEY = the button's key)
SPIN_CSS = """<style>
/* Like a browser tab loading: the arrow is hidden and a thin arc goes round, in the button's colour */
.st-key-KEY button span[data-testid="stIconMaterial"] { -webkit-text-fill-color: transparent; position: relative; }
.st-key-KEY button span[data-testid="stIconMaterial"]::after { content: ""; position: absolute; inset: -1px;
  border-radius: 50%; border: 2.5px solid currentColor; border-left-color: transparent;
  animation: tr-arc .8s linear infinite; }
.st-key-KEY button:hover, .st-key-KEY button:active { transform: none; }
@keyframes tr-arc { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .st-key-KEY button span[data-testid="stIconMaterial"]::after { animation-duration: 2.5s; } }
</style>"""


def before_open(d, lean_line, now):
    """'Before the open' card: overnight global cues (shown until 09:15, and after the close for tomorrow)."""
    items = (d or {}).get("items") or {}
    if not items:
        return ('<div class="gcues"><b>Before the open</b><span class="sub">Global cues couldn\'t be read just now '
                "(Yahoo Finance). The pre-open read appears from 09:08.</span></div>")
    groups = {}
    for v in items.values():
        groups.setdefault(v["group"], []).append(v)
    rows = []
    for g in ("US close", "US futures now", "Asia now", "Others"):
        for v in groups.get(g, []):
            col = "var(--call)" if v["chg_pct"] > 0 else "var(--put)" if v["chg_pct"] < 0 else "var(--muted)"
            if v["weight"] < 0:     # up is bad for India: colour by what it means, not by the sign
                col = "var(--put)" if v["chg_pct"] > 0 else "var(--call)" if v["chg_pct"] < 0 else "var(--muted)"
            rows.append(f'<div class="gc-row"><span>{escape(v["name"])}<small>{escape(g)}</small></span>'
                        f'<b style="color:{col}">{v["chg_pct"]:+.2f}%</b></div>')
    age = int((time.time() - d.get("fetched", time.time())) / 60)
    return ('<div class="gcues"><div class="gc-head"><b>Before the open</b>'
            f'<span>global cues · {age} min ago</span></div>'
            f'<p class="gc-read">{escape(lean_line)}</p>' + "".join(rows) +
            '<p class="gc-fine">GIFT Nifty isn\'t shown: it has no free official feed this app can read reliably. '
            "From 09:08 the NSE pre-open read takes over.</p></div>"
            "<style>.gcues { padding: .8rem 1rem; border-radius: 16px; border: 1px solid var(--line); background: var(--surface); "
            "margin-bottom: 1rem; } .gcues .gc-head { display: flex; justify-content: space-between; align-items: baseline; } "
            ".gcues .gc-head span, .gcues .sub { color: var(--muted); font-size: .76rem; display: block; } "
            ".gcues .gc-read { margin: .45rem 0 .5rem; font-size: .93rem; line-height: 1.45; } "
            ".gcues .gc-row { display: flex; justify-content: space-between; padding: .3rem 0; border-top: 1px solid var(--line); "
            "font-size: .88rem; } .gcues .gc-row small { color: var(--muted); font-size: .72rem; margin-left: .45rem; } "
            ".gcues .gc-row b { font-variant-numeric: tabular-nums; } .gcues .gc-fine { color: var(--muted); font-size: .72rem; "
            "margin: .45rem 0 0; }</style>")


def _prem_vs_buy(prem, avg):
    """'≈ ₹14.07 premium (−21%)': the option's price at a level, against your buy price."""
    if not isinstance(prem, (int, float)):
        return ""
    ch = f' <span style="color:{"var(--call)" if prem > avg else "var(--put)"}">({(prem / avg - 1) * 100:+.0f}%)</span>' \
        if isinstance(avg, (int, float)) and avg else ""
    return f'<span class="sub">≈ ₹{fmt(prem)} premium{ch}</span>'


def other_positions(rows, symbol):
    """Open F&O positions that aren't on this tab's index: live P&L only (exit / stop-loss in Groww)."""
    items = []
    for row in rows:
        sym, qty, avg, ltp = row[:4]
        label = row[4] if len(row) > 4 else contract_name(sym)
        if isinstance(ltp, (int, float)):
            pl = (ltp - avg) * qty
            pct = (ltp / avg - 1) * 100 * (1 if qty > 0 else -1) if avg else 0   # sold: a fall is a gain
            col = "var(--call)" if pl >= 0 else "var(--put)"
            now = f"₹{ltp:,.2f}"
            plt = f'<b style="color:{col}">{"+" if pl >= 0 else "−"}₹{abs(pl):,.0f}</b><small>{pct:+.1f}%</small>'
        else:
            now, plt = "–", '<b class="muted">price n/a</b>'
        items.append(f'<div class="op-row"><div><b>{escape(label)}</b>'
                     f'<small>{qty:+.0f} qty · avg ₹{avg:,.2f} · now {now}</small></div><div class="op-pl">{plt}</div></div>')
    return html(
        '<div class="other-pos">',
        f'<div class="op-head"><b>Other positions</b><span>not {escape(symbol)} · F&amp;O and MCX · exit or stop-loss in the Groww app</span></div>',
        "".join(items), "</div>",
        "<style>.other-pos { margin: .4rem 0 1.2rem; padding: .75rem 1rem; border-radius: 16px; border: 1px solid var(--line); "
        "background: var(--surface); } .other-pos .op-head { display: flex; justify-content: space-between; flex-wrap: wrap; "
        "gap: .2rem .8rem; align-items: baseline; margin-bottom: .35rem; } .other-pos .op-head span { color: var(--muted); "
        "font-size: .76rem; } .other-pos .op-row { display: flex; justify-content: space-between; gap: .8rem; padding: .55rem 0; "
        "border-top: 1px solid var(--line); } .other-pos .op-row small { display: block; color: var(--muted); font-size: .78rem; "
        "font-variant-numeric: tabular-nums; } .other-pos .op-pl { text-align: right; font-variant-numeric: tabular-nums; "
        "white-space: nowrap; }</style>",
    )


# Only on Index F&O: leftovers from the Commodities / Stocks tabs are hidden at once instead of lingering
# unstyled. (Not global: on those tabs it hid their own cards for a moment on every refresh: the blinking.)
INDEX_ONLY_CSS = """<style>
[data-stale="true"]:has(.stk, .cmd, .sec-note, .sec-h, .sec-empty),
.stale-element:has(.stk, .cmd, .sec-note, .sec-h, .sec-empty) { display: none !important; }
/* Parts that only exist on Commodities / Stocks (their "Ask Claude" buttons, cards, refresh row, chat) never
   belong on this tab: hide any that linger for a moment after switching here */
[class*="st-key-ask_"], [class*="st-key-stk_"], [class*="st-key-cmd_card_"], [class*="st-key-pos_card_"],
[class*="st-key-secrefresh_"], [class*="st-key-refresh_btn_"], .checks
  { display: none !important; }
</style>"""
