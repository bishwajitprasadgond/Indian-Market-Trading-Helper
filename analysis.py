"""Levels, option-premium estimate, rule-based signals, position sizing, forecast."""

import math
from datetime import datetime, time as dtime

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.metrics import roc_auc_score

import config as C

IST = "Asia/Kolkata"
OPEN, CLOSE = dtime(9, 15), dtime(15, 30)


# ---------------------------------------------------------------- helpers
def now_ist() -> datetime:
    return pd.Timestamp.now(tz=IST).to_pydatetime()


def market_is_open(last_bar: pd.Timestamp) -> bool:
    n = pd.Timestamp.now(tz=IST)
    in_hours = n.weekday() < 5 and OPEN <= n.time() <= CLOSE
    return bool(in_hours and (n - last_bar) < pd.Timedelta(minutes=20))


def _ncdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bs_option(spot, strike, years, iv, kind, r=C.RISK_FREE):
    """Black-Scholes price and delta. kind: 'CE' or 'PE'."""
    years = max(years, 1 / (365 * 24))
    sd = iv * math.sqrt(years)
    d1 = (math.log(spot / strike) + (r + iv**2 / 2) * years) / sd
    d2 = d1 - sd
    if kind == "CE":
        return spot * _ncdf(d1) - strike * math.exp(-r * years) * _ncdf(d2), _ncdf(d1)
    return strike * math.exp(-r * years) * _ncdf(-d2) - spot * _ncdf(-d1), _ncdf(d1) - 1


def years_to_expiry(expiry) -> float:
    exp = pd.Timestamp(expiry).tz_localize(IST) + pd.Timedelta(hours=15, minutes=30)
    return max((exp - pd.Timestamp.now(tz=IST)).total_seconds(), 0) / (365 * 24 * 3600)


# ---------------------------------------------------------------- levels
def pivots(daily: pd.DataFrame, today, include_today: bool = False) -> dict:
    """Classic pivots from the most recent *completed* session.
    include_today=True once today's session is over (levels then apply to the NEXT session)."""
    d = daily[daily.index.date <= today] if include_today else daily[daily.index.date < today]
    p = d.iloc[-1]
    h, l, c = float(p.High), float(p.Low), float(p.Close)
    pv = (h + l + c) / 3
    return {
        "date": str(d.index[-1].date()),
        "R2": pv + (h - l), "R1": 2 * pv - l, "PIVOT": pv, "S1": 2 * pv - h, "S2": pv - (h - l),
        "prev_high": h, "prev_low": l, "prev_close": c,
    }


def round_levels(spot: float, step=100, n=2):
    base = round(spot / step) * step
    return [base + i * step for i in range(-n, n + 1)]


# ---------------------------------------------------------------- signals
def _atr(df: pd.DataFrame, n=14) -> float:
    pc = df.Close.shift()
    tr = pd.concat([df.High - df.Low, (df.High - pc).abs(), (df.Low - pc).abs()], axis=1).max(axis=1)
    # median, not mean: Yahoo index feeds occasionally carry one-off spike bars (e.g. closing-auction prints)
    return float(tr.tail(max(n, 50)).median() * 1.25)


def build_signal(nifty: pd.DataFrame, bank: pd.DataFrame, lv: dict, vix: float, market_open: bool = True,
                 step: int = 50, stop_override: float = 0) -> dict:
    """Implements the plan: PE below S1, CE above R1, else WAIT. Uses the last *completed* 5m bar."""
    today = nifty.index[-1].date()
    day = nifty[nifty.index.date == today]
    bank_day = bank[bank.index.date == today]
    spot = float(day.Close.iloc[-1])
    last_done = day.iloc[-2] if len(day) > 1 else day.iloc[-1]   # last fully closed candle
    atr = _atr(nifty)
    pe_trig, ce_trig = lv["S1"], lv["R1"]
    raw_stop = max(2 * atr, 0.002 * float(nifty.Close.iloc[-1]))   # >= 0.2% of price, ~2x 5m ATR
    stop_pts = float(max(step, round(raw_stop / step) * step))
    if stop_override > 0:                     # user-set stop distance wins over the automatic one
        stop_pts = float(stop_override)

    bank_chg = float(bank_day.Close.iloc[-1] / bank_day.Open.iloc[0] - 1) if len(bank_day) else 0.0
    nifty_chg = float(day.Close.iloc[-1] / day.Open.iloc[0] - 1)
    t = day.index[-1].time()
    window_ok = dtime(9, 30) <= t <= dtime(15, 15)
    chop_window = dtime(11, 30) <= t <= dtime(13, 30)

    side, reasons = "WAIT", []
    if float(last_done.Close) < pe_trig:
        side = "PE"
        reasons.append(f"5m candle closed {last_done.Close:,.0f} below S1 {pe_trig:,.0f}")
        if bank_chg >= 0:
            side = "WAIT"; reasons.append("Bank NIFTY not confirming weakness")
    elif float(last_done.Close) > ce_trig:
        side = "CE"
        reasons.append(f"5m candle closed {last_done.Close:,.0f} above R1 {ce_trig:,.0f}")
        if bank_chg <= 0:
            side = "WAIT"; reasons.append("Bank NIFTY not confirming strength")
    else:
        reasons.append(f"Inside range {pe_trig:,.0f}-{ce_trig:,.0f}: no edge")

    if not market_open:
        side = "WAIT"
        reasons = ["Market closed - levels below are the PLAN for the next session"] + reasons
    if side != "WAIT" and not window_ok:
        reasons.append("Outside 09:30-15:15 entry window"); side = "WAIT"
    if side != "WAIT" and chop_window:
        reasons.append("11:30-13:30 low-momentum window: caution")

    sgn = -1 if side == "PE" else 1
    entry = pe_trig if side == "PE" else ce_trig
    plan = None
    if side != "WAIT":
        plan = {
            "entry_index": entry, "stop_index": entry - sgn * stop_pts,
            "t1": entry + sgn * stop_pts, "t2": entry + sgn * 2 * stop_pts, "t3": entry + sgn * 3 * stop_pts,
        }
    return {
        "side": side, "reasons": reasons, "spot": spot, "atr5": atr, "stop_pts": stop_pts,
        "pe_trigger": pe_trig, "ce_trigger": ce_trig, "bank_chg_pct": bank_chg * 100,
        "nifty_chg_pct": nifty_chg * 100, "plan": plan, "window_ok": window_ok, "chop_window": chop_window,
    }


# ---------------------------------------------------------------- sizing
def size_trade(spot: float, vix: float, stop_pts: float, inst: dict, expiry, *, capital: float,
               max_risk: float, lot: int, lots: int) -> dict:
    """Model-estimated premiums (Black-Scholes, IV=VIX). NOT live quotes.
    Everything here is driven by the user's capital, risk budget, lot size and lots to trade."""
    step = inst["step"]
    T = years_to_expiry(expiry)
    iv = vix / 100
    atm = round(spot / step) * step
    gap = step * 2
    rows = []
    for kind, strikes in (("CE", [atm, atm + gap, atm + 2 * gap]), ("PE", [atm, atm - gap, atm - 2 * gap])):
        for k in strikes:
            prem, delta = bs_option(spot, k, T, iv, kind)
            lot_cost = prem * lot
            loss_lot = abs(delta) * stop_pts * lot          # est. loss per lot if the index hits the stop
            by_cap = int(capital // lot_cost) if lot_cost > 0 else 0
            by_risk = int(max_risk // loss_lot) if loss_lot > 0 else 0
            max_lots = min(by_cap, by_risk)
            cost, loss = lot_cost * lots, loss_lot * lots
            rows.append({
                "contract": f"{k} {kind}", "strike": k, "kind": kind,
                "est_premium": round(prem, 1), "delta": round(delta, 2),
                "lot_cost": round(lot_cost), "loss_per_lot": round(loss_lot),
                "max_lots": max_lots, "cost": round(cost), "loss": round(loss),
                "fits": bool(max_lots >= lots and cost <= capital and loss <= max_risk),
            })
    fits = [r for r in rows if r["fits"]]
    best = max(rows, key=lambda r: r["max_lots"])
    if fits:
        verdict = f"{lots} lot(s) fit your ₹{max_risk:,.0f} risk budget on {len(fits)} of {len(rows)} contracts."
    elif best["max_lots"] >= 1:
        verdict = (f"{lots} lot(s) exceed your budget. Largest size that fits: "
                   f"{best['max_lots']} lot(s) of {best['contract']}.")
    else:
        verdict = f"Not even 1 lot fits your ₹{max_risk:,.0f} risk budget at a {stop_pts:.0f}-pt stop."
    return {
        "rows": rows, "verdict": verdict, "tradable": bool(fits), "lots": lots, "lot": lot,
        "max_risk": max_risk, "capital": capital, "best_max_lots": best["max_lots"],
        "max_index_move_for_1lot_atm": round(max_risk / (0.5 * lot), 1) if lot else None,
        "expiry": str(expiry), "iv_used": iv, "years_to_expiry": T,
        "note": "Model estimates from India VIX - verify on Groww option chain.",
    }


# ---------------------------------------------------------------- forecast
FEATURES = ["ret1", "ret3", "ret6", "ret12", "vol6", "vol36", "rsi", "dist_ema20", "ema_trend",
            "day_ret", "tod", "rel_bank", "vix", "vix_chg"]


def _rsi(s: pd.Series, n=14):
    d = s.diff()
    up, dn = d.clip(lower=0).ewm(alpha=1 / n).mean(), (-d.clip(upper=0)).ewm(alpha=1 / n).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def make_features(nifty: pd.DataFrame, bank: pd.DataFrame, vix: pd.DataFrame) -> pd.DataFrame:
    c = nifty.Close
    f = pd.DataFrame(index=nifty.index)
    r = np.log(c).diff()
    for k in (1, 3, 6, 12):
        f[f"ret{k}"] = np.log(c).diff(k)
    f["vol6"], f["vol36"] = r.rolling(6).std(), r.rolling(36).std()
    f["rsi"] = _rsi(c)
    e20, e50 = c.ewm(span=20).mean(), c.ewm(span=50).mean()
    f["dist_ema20"], f["ema_trend"] = c / e20 - 1, e20 / e50 - 1
    day = pd.Series(nifty.index.date, index=nifty.index)
    f["day_ret"] = c / c.groupby(day).transform("first") - 1
    f["tod"] = (nifty.index.hour * 60 + nifty.index.minute - 555) / 375
    bc = bank.Close.reindex(nifty.index, method="ffill")
    f["rel_bank"] = np.log(bc).diff(6) - np.log(c).diff(6)
    vc = vix.Close.reindex(nifty.index, method="ffill")
    f["vix"], f["vix_chg"] = vc, vc.pct_change(6)
    f["target"] = (np.log(c).groupby(day).shift(-C.HORIZON_BARS) - np.log(c))
    return f.replace([np.inf, -np.inf], np.nan)


def train_model(nifty, bank, vix) -> dict:
    f = make_features(nifty, bank, vix)
    live = f[FEATURES].iloc[[-1]]
    d = f.dropna(subset=FEATURES + ["target"])
    X, y = d[FEATURES], (d.target > 0).astype(int)
    cut = int(len(d) * 0.75)                       # time-ordered split, no shuffling
    mk = lambda: GradientBoostingClassifier(n_estimators=120, max_depth=2, learning_rate=0.05,
                                            subsample=0.8, random_state=7)
    m = mk().fit(X.iloc[:cut], y.iloc[:cut])
    p = m.predict_proba(X.iloc[cut:])[:, 1]
    yt = y.iloc[cut:]
    acc = float(((p > 0.5) == yt).mean())
    base = float(max(yt.mean(), 1 - yt.mean()))
    auc = float(roc_auc_score(yt, p)) if yt.nunique() > 1 else 0.5
    final = mk().fit(X, y)
    p_up = float(final.predict_proba(live.fillna(0))[:, 1][0])
    return {
        "model": final, "p_up_raw": p_up, "oos_accuracy": acc, "baseline": base, "oos_auc": auc,
        "n_train": int(len(d)), "trained_at": now_ist().isoformat(timespec="seconds"),
        "has_edge": bool(auc > 0.53 and acc > base + 0.01),
    }


def forecast(nifty, bank, vix_df, daily, model_info: dict) -> dict:
    spot = float(nifty.Close.iloc[-1])
    r = np.log(nifty.Close).diff().dropna()
    # EWMA per-bar volatility -> horizon cone
    sig_bar = float(np.sqrt((r.tail(500) ** 2).ewm(span=60).mean().iloc[-1]))
    cone = []
    for k in range(0, C.HORIZON_BARS + 1):
        s = spot * sig_bar * math.sqrt(k)
        cone.append({"k": k, "lo": spot - s, "hi": spot + s, "lo2": spot - 2 * s, "hi2": spot + 2 * s})

    # next-session range: blend implied (VIX) and realised daily vol
    dr = np.log(daily.Close).diff().dropna()
    real_d = float(np.sqrt((dr.tail(120) ** 2).ewm(span=20).mean().iloc[-1]))
    impl_d = float(vix_df.Close.iloc[-1]) / 100 / math.sqrt(252)
    sig_d = 0.5 * real_d + 0.5 * impl_d
    close = float(daily.Close.iloc[-1])

    # trend regime from daily EMAs
    dc = daily.Close
    e10, e20, e50 = (dc.ewm(span=s).mean().iloc[-1] for s in (10, 20, 50))
    trend = "UP" if close > e20 > e50 else "DOWN" if close < e20 < e50 else "SIDEWAYS"

    p_raw = model_info["p_up_raw"]
    # shrink toward 50% unless the model showed out-of-sample skill
    w = 0.6 if model_info["has_edge"] else 0.15
    p_up = 0.5 + w * (p_raw - 0.5)
    bias = "BULLISH" if p_up > 0.54 else "BEARISH" if p_up < 0.46 else "NEUTRAL"
    return {
        "spot": spot, "horizon_min": C.HORIZON_BARS * 5, "p_up": p_up, "p_up_raw": p_raw, "bias": bias,
        "sigma_1h_pts": spot * sig_bar * math.sqrt(C.HORIZON_BARS), "cone": cone,
        "next_day": {
            "from_close": close, "sigma_pts": close * sig_d, "lo_1s": close * (1 - sig_d), "hi_1s": close * (1 + sig_d),
            "lo_2s": close * (1 - 2 * sig_d), "hi_2s": close * (1 + 2 * sig_d),
            "real_vol_ann": real_d * math.sqrt(252) * 100, "implied_vol_ann": impl_d * math.sqrt(252) * 100,
        },
        "trend": trend, "ema10": float(e10), "ema20": float(e20), "ema50": float(e50),
        "model": {k: model_info[k] for k in ("oos_accuracy", "baseline", "oos_auc", "n_train", "trained_at", "has_edge")},
    }
