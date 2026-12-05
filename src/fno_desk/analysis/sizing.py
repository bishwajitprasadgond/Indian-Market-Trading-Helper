"""Option premium estimate (Black-Scholes) and position sizing against the user's budget."""
import math

import pandas as pd

from ..core import config as C
from ..core.clock import IST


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
                "contract": f"{k:g} {kind}", "strike": k, "kind": kind,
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
