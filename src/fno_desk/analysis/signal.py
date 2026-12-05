"""Turn indicators into one of: ENTER (PE/CE), WATCH (WATCH_PE/WATCH_CE) or WAIT."""
from datetime import time as dtime

import pandas as pd

from .indicators import atr, rsi


def build_signal(main: pd.DataFrame, conf: pd.DataFrame, lv: dict, vix: float, market_open: bool = True,
                 step: int = 50, stop_override: float = 0, p_up: float | None = None) -> dict:
    """Score the market, then choose between ENTER (PE/CE), WATCH (WATCH_PE/WATCH_CE) and WAIT.

    1. Each indicator votes +1 (bullish), -1 (bearish) or 0. The sum is the score.
    2. |score| >= 3 gives a lean. A lean names the level that must break to enter.
    3. ENTER needs the trigger to have broken on a closed 5m candle, the market open, inside the entry
       window, the move not already extended, and the confirmation index not against it.
       Anything short of that is WATCH, with the exact condition still missing.
    """
    today = main.index[-1].date()
    day = main[main.index.date == today]
    conf_day = conf[conf.index.date == today]
    spot = float(day.Close.iloc[-1])
    done = day.iloc[-2] if len(day) > 1 else day.iloc[-1]          # last fully closed candle
    close_done = float(done.Close)
    bar_atr = atr(main)
    raw_stop = max(2 * bar_atr, 0.002 * spot)                        # >= 0.2% of price, about 2x 5m ATR
    stop_pts = float(max(step, round(raw_stop / step) * step))
    if stop_override > 0:                                            # a user-set stop wins
        stop_pts = float(stop_override)

    ema9 = float(main.Close.ewm(span=9, adjust=False).mean().iloc[-1])
    ema21 = float(main.Close.ewm(span=21, adjust=False).mean().iloc[-1])
    rsi_now = float(rsi(main.Close).iloc[-1])
    day_chg = spot / float(day.Open.iloc[0]) - 1
    conf_chg = float(conf_day.Close.iloc[-1] / conf_day.Open.iloc[0] - 1) if len(conf_day) else 0.0
    t = day.index[-1].time()
    window_ok = dtime(9, 30) <= t <= dtime(15, 15)
    chop_window = dtime(11, 30) <= t <= dtime(13, 30)

    or_bars = day[day.index.time < dtime(9, 30)]                     # opening range: first 15 minutes
    or_ok = len(or_bars) >= 3 and len(day) > 3
    or_hi, or_lo = (float(or_bars.High.max()), float(or_bars.Low.min())) if or_ok else (None, None)

    comps = []

    def add(name, v, why):
        comps.append({"name": name, "value": int(v), "why": why})

    pv = lv["PIVOT"]
    add("Trend", 1 if ema9 > ema21 else -1, f"EMA 9 {ema9:,.0f} {'above' if ema9 > ema21 else 'below'} EMA 21 {ema21:,.0f}")
    add("Price vs EMA 21", 1 if spot > ema21 else -1, f"Price {spot:,.0f} {'above' if spot > ema21 else 'below'} EMA 21")
    add("Pivot", 1 if spot > pv else -1, f"Price {'above' if spot > pv else 'below'} pivot {pv:,.0f}")
    add("Day move", 1 if day_chg >= 0.001 else -1 if day_chg <= -0.001 else 0, f"{day_chg * 100:+.2f}% from today's open")
    add("Confirmation index", 1 if conf_chg >= 0.001 else -1 if conf_chg <= -0.001 else 0, f"{conf_chg * 100:+.2f}% today")
    add("Momentum", 1 if rsi_now >= 55 else -1 if rsi_now <= 45 else 0, f"RSI(14) {rsi_now:.0f}")
    if or_ok:
        add("Opening range", 1 if spot > or_hi else -1 if spot < or_lo else 0, f"Range {or_lo:,.0f} to {or_hi:,.0f}")
    if p_up is not None:
        add("Forecast", 1 if p_up >= 0.55 else -1 if p_up <= 0.45 else 0, f"{p_up * 100:.1f}% chance of a higher price in 60 min")
    score, n = sum(c["value"] for c in comps), len(comps)
    lean = "BULLISH" if score >= 3 else "BEARISH" if score <= -3 else "NEUTRAL"

    bear = [("S1", lv["S1"])] + ([("opening-range low", or_lo)] if or_ok else [])
    bull = [("R1", lv["R1"])] + ([("opening-range high", or_hi)] if or_ok else [])
    side, reasons, watch, plan = "WAIT", [f"Lean {lean.lower()}: score {score:+d} of ±{n}"], None, None
    direction = {"BEARISH": "PE", "BULLISH": "CE"}.get(lean)

    if direction:
        sgn = -1 if direction == "PE" else 1
        levels = bear if direction == "PE" else bull
        broken = [(nm, v) for nm, v in levels if (close_done < v if sgn < 0 else close_done > v)]
        pick = max if sgn < 0 else min                                # first level crossed / nearest level
        nm, v = pick(broken or levels, key=lambda x: x[1])
        extended = bool(broken) and abs(close_done - v) > 1.5 * stop_pts
        against = conf_chg > 0.001 if direction == "PE" else conf_chg < -0.001
        word = "below" if sgn < 0 else "above"
        blockers = []
        if not broken:
            blockers.append(f"Needs a 5m close {word} {v:,.0f} ({nm})")
        elif extended:
            blockers.append(f"Move is extended ({abs(close_done - v):,.0f} pts past {nm}); wait for a retest")
        if not market_open:
            blockers.append("Market is closed")
        elif not window_ok:
            blockers.append("Outside the 09:30-15:15 entry window")
        if against:
            blockers.append("Confirmation index is moving against it")
        side = direction if not blockers else f"WATCH_{direction}"
        reasons += blockers
        if side == direction and chop_window:
            reasons.append("11:30-13:30 is a low-momentum window: be selective")
        watch = {"side": direction, "level": v, "name": nm, "rule": f"Buy {direction} if a 5m candle closes {word} {v:,.0f} ({nm})"}
        entry = close_done if (broken and not extended) else v
        plan = {"entry_index": entry, "stop_index": entry - sgn * stop_pts, "t1": entry + sgn * stop_pts,
                "t2": entry + sgn * 2 * stop_pts, "t3": entry + sgn * 3 * stop_pts, "active": side == direction}
    else:
        reasons.append("Indicators disagree, so there is no clear direction")
        watch = {"side": None, "level": None, "name": None,
                 "rule": f"Wait for a clear lean, then a 5m close below {lv['S1']:,.0f} (PE) or above {lv['R1']:,.0f} (CE)"}

    return {
        "side": side, "lean": lean, "score": int(score), "score_max": int(n), "components": comps,
        "reasons": reasons, "watch": watch, "plan": plan, "spot": spot, "atr5": bar_atr, "stop_pts": stop_pts,
        "pe_trigger": lv["S1"], "ce_trigger": lv["R1"], "or_high": or_hi, "or_low": or_lo,
        "bank_chg_pct": conf_chg * 100, "nifty_chg_pct": day_chg * 100, "window_ok": window_ok, "chop_window": chop_window,
    }
