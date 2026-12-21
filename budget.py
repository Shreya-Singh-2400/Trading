"""
What the current suggestion costs, set against the F&O balance.

For a BUY CALL / BUY PUT signal it returns up to two choices:
  - "suggested": the rules' contract, its cost per lot, how many lots the
    balance covers, and how much to add if it covers none
  - "affordable": only when the suggested one doesn't fit, the strike closest
    to it (same side, same expiry, further out of the money) whose one lot
    fits the balance; cheaper strikes move less with the index and lose value
    faster, so it is never picked below CHEAPEST_DELTA

The money figures are premium x lot size and leave out brokerage and taxes
(roughly Rs 20-60 per order on top).
"""

import math

import pandas as pd

import config


def _num(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if value == value and value > 0 else None


def _option(contract, lot, balance):
    price = _num(contract.get("ltp"))
    if not price:
        return None
    lot_cost = price * lot
    lots = int(balance // lot_cost) if balance else 0
    return {
        "contract": contract,
        "lot_size": lot,
        "price": price,
        "lot_cost": round(lot_cost, 2),
        "lots_affordable": lots,
        "shortfall": round(max(lot_cost - (balance or 0), 0), 2),
    }


def _cheaper_strike(chain, contract, lot, balance, min_delta=None):
    rows = chain.get("rows") if chain else None
    if rows is None or rows.empty or not balance:
        return None

    side = contract["side"].lower()
    ltp = rows[f"{side}_ltp"].fillna(0)
    ok = rows[(ltp > 0) & (ltp * lot <= balance)]
    if f"{side}_volume" in ok:
        traded = ok[ok[f"{side}_volume"].fillna(0) > 0]
        ok = traded if not traded.empty else ok
    if f"{side}_delta" in ok:
        ok = ok[ok[f"{side}_delta"].abs().fillna(1) >= (config.CHEAPEST_DELTA if min_delta is None else min_delta)]
    # Further out of the money only: higher strikes for calls, lower for puts.
    ok = ok[ok["strike"] > contract["strike"]] if side == "ce" else ok[ok["strike"] < contract["strike"]]
    if ok.empty:
        return None

    row = ok.loc[(ok["strike"] - contract["strike"]).abs().idxmin()]
    delta = row.get(f"{side}_delta")
    return {
        "side": contract["side"],
        "expiry": contract.get("expiry"),
        "strike": float(row["strike"]),
        "trading_symbol": row.get(f"{side}_symbol"),
        "ltp": float(row[f"{side}_ltp"]),
        "delta": round(float(delta), 3) if delta is not None and delta == delta else None,
    }


def _budget_strike(chain, side, lot, budget, today=None):
    """
    The strongest contract (highest |delta|, up to 0.60) on one expiry whose
    one lot costs at most `budget`, skipping strikes below CHEAPEST_DELTA.
    """
    rows = chain.get("rows") if chain else None
    if rows is None or rows.empty or not budget:
        return None
    if today and str(chain.get("expiry"))[:10] == str(today)[:10]:
        return None   # expiring today: too risky to suggest on price alone

    s = side.lower()
    ltp = rows[f"{s}_ltp"].fillna(0)
    ok = rows[(ltp > 0) & (ltp * lot <= budget)]
    if f"{s}_volume" in ok:
        traded = ok[ok[f"{s}_volume"].fillna(0) > 0]
        ok = traded if not traded.empty else ok
    if ok.empty:
        return None

    if f"{s}_delta" in ok and ok[f"{s}_delta"].notna().any():
        d = ok[f"{s}_delta"].abs()
        ok = ok[(d >= config.CHEAPEST_DELTA) & (d <= 0.60)]
        if ok.empty:
            return None
        row = ok.loc[ok[f"{s}_delta"].abs().idxmax()]
    else:
        row = ok.loc[ok[f"{s}_ltp"].idxmax()]

    delta = row.get(f"{s}_delta")
    return {
        "side": side.upper(),
        "expiry": chain.get("expiry"),
        "strike": float(row["strike"]),
        "trading_symbol": row.get(f"{s}_symbol"),
        "ltp": float(row[f"{s}_ltp"]),
        "delta": round(float(delta), 3) if delta is not None and delta == delta else None,
    }


def buy_plan(rec, chains, balance, symbol_key, today=None):
    """None when there's nothing to buy; else {"suggested", "affordable", "balance", "product"}."""

    if rec.get("action") not in ("BUY_CALL", "BUY_PUT"):
        return None

    contract = rec.get("next_contract") if rec.get("expiry_alert") and rec.get("next_contract") else rec.get("contract")
    if not contract or not contract.get("trading_symbol"):
        return None

    lot = config.SYMBOLS[symbol_key].get("lot_size", 75)
    suggested = _option(contract, lot, balance)
    if not suggested:
        return None

    affordable = None
    if balance is not None and suggested["lots_affordable"] == 0:
        chain = next((c for c in chains if c and c.get("expiry") == contract.get("expiry")), None)
        cheaper = _cheaper_strike(chain, contract, lot, balance)
        far = False
        if not cheaper:
            # Nothing sensible fits: show the strongest one that does, down to a
            # very low delta, clearly marked as a long shot.
            cheaper = _cheaper_strike(chain, contract, lot, balance, min_delta=config.LONG_SHOT_DELTA)
            far = bool(cheaper)
        affordable = _option(cheaper, lot, balance) if cheaper else None
        if affordable:
            affordable["long_shot"] = far

    # BTST: never offer a contract that expires today or tomorrow (overnight decay / expiry-day swings)
    if rec.get("mode") == "btst" and today:
        t0 = pd.Timestamp(str(today)[:10])
        chains = [c for c in chains if c and c.get("expiry")
                  and (pd.Timestamp(str(c["expiry"])[:10]) - t0).days > 1]

    # Picks within your per-lot budget (e.g. Rs 10,000), one per loaded expiry
    budget = config.TRADE_BUDGET.get(symbol_key)
    within = []
    if budget:
        seen = {contract["trading_symbol"]}
        if affordable:
            seen.add(affordable["contract"]["trading_symbol"])
        for chain in chains:
            pick = _budget_strike(chain, contract["side"], lot, budget, today)
            if pick and pick["trading_symbol"] not in seen:
                seen.add(pick["trading_symbol"])
                within.append(_option(pick, lot, balance))

    return {
        "suggested": suggested,
        "affordable": affordable,
        "within_budget": [w for w in within if w],
        "budget": budget,
        "balance": balance,
        # BTST is held overnight (NRML); scalps and 30-minute trades are intraday (MIS).
        "symbol": symbol_key,
        "product": "NRML" if rec.get("mode") == "btst" or rec.get("style") == "btst" else "MIS",
    }


def limit_price(quote, expected=None):
    """
    Ask if quoted, else last price plus a small buffer, rounded up to the 0.05 tick.
    None if there's no price, or if it is more than 30% away from the premium the
    dashboard showed (a sign of a bad quote; better to refuse than to overpay).
    """
    ask = _num(quote.get("ask"))
    ltp = _num(quote.get("ltp"))
    raw = ask or (ltp * (1 + config.LIMIT_BUFFER_PCT / 100) if ltp else None)
    if not raw:
        return None
    expected = _num(expected)
    if expected and abs(raw / expected - 1) > 0.30:
        return None
    return round(math.ceil(raw / 0.05) * 0.05, 2)


def exit_price(quote, expected=None):
    """
    Price for a SELL that closes a position: the bid if quoted, else last price
    minus a small buffer, rounded down to the 0.05 tick. None if missing or more
    than 30% away from the premium shown (a sign of a bad quote).
    """
    bid = _num(quote.get("bid"))
    ltp = _num(quote.get("ltp"))
    raw = bid or (ltp * (1 - config.LIMIT_BUFFER_PCT / 100) if ltp else None)
    if not raw:
        return None
    expected = _num(expected)
    if expected and abs(raw / expected - 1) > 0.30:
        return None
    return max(round(math.floor(raw / 0.05) * 0.05, 2), 0.05)


def charges(buy_value, sell_value):
    """
    Groww charges for one NSE option round trip (buy + sell), in rupees, from groww.in/pricing/futures-and-options:
      brokerage   Rs 20 per executed order (BROKERAGE_PER_ORDER)
      STT         0.15% of the sell premium
      exchange    0.03503% of premium turnover (NSE), buy and sell
      SEBI fee    0.0001% of turnover, buy and sell
      IPFT        0.0005% of turnover, buy and sell
      GST         18% on brokerage + exchange + SEBI + IPFT
      stamp duty  0.003% of the buy
    An estimate; the contract note has the exact figure.
    """
    turnover = buy_value + sell_value
    brokerage = config.BROKERAGE_PER_ORDER * 2
    exchange = 0.0003503 * turnover
    sebi = 0.000001 * turnover
    ipft = 0.000005 * turnover
    gst = 0.18 * (brokerage + exchange + sebi + ipft)
    stt = 0.0015 * sell_value
    stamp = 0.00003 * buy_value
    return round(brokerage + exchange + sebi + ipft + gst + stt + stamp, 2)
