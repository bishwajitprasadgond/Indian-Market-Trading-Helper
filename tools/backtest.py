"""Replay the signal rules over history to see what they would have done.

    python tools/backtest.py [market_key] [days]

Entry: the open of the bar after the rules say PE/CE. Exit: stop, 2R target or 15:20.
Measured in R (1R = the stop distance). It ignores brokerage, taxes, slippage and option pricing,
so treat it as a sanity check of the rules, not a profit forecast.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pandas as pd  # noqa: E402

from fno_desk.analysis.levels import pivots  # noqa: E402
from fno_desk.analysis.signal import build_signal  # noqa: E402
from fno_desk.core import config as C  # noqa: E402
from fno_desk.core import settings as S  # noqa: E402
from fno_desk.core.clock import dtime  # noqa: E402
from fno_desk.data import feed  # noqa: E402


def run(key="nifty", days=40, target_r=2.0):
    inst = S.instrument(key)
    conf_inst = S.instrument(inst["confirm"])
    d = feed.fetch_all(inst["symbol"], conf_inst["symbol"], C.VIX_SYMBOL)
    main, conf, vix, daily = d["main"], d["confirm"], d["vix"], d["daily"]
    dates = sorted(set(main.index.date))[-days:]
    trades = []
    for day in dates:
        bars = main[main.index.date == day]
        lv = pivots(daily, day, include_today=False)
        if len(bars) < 40:
            continue
        pos = None
        for i in range(8, len(bars) - 1):
            ts = bars.index[i]
            if pos:                                            # manage the open trade on this bar
                b = bars.iloc[i]
                hit_stop = b.Low <= pos["stop"] if pos["dir"] > 0 else b.High >= pos["stop"]
                hit_tgt = b.High >= pos["tgt"] if pos["dir"] > 0 else b.Low <= pos["tgt"]
                if hit_stop or hit_tgt or ts.time() >= dtime(15, 20):
                    px = pos["stop"] if hit_stop else pos["tgt"] if hit_tgt else float(b.Close)
                    r = (px - pos["entry"]) * pos["dir"] / pos["risk"]
                    trades.append({"day": str(day), "side": pos["side"], "r": r,
                                   "exit": "stop" if hit_stop else "target" if hit_tgt else "eod"})
                    pos = None
                continue
            if ts.time() < dtime(9, 30) or ts.time() > dtime(14, 45):
                continue
            loc = main.index.get_loc(ts)
            hist = main.iloc[max(0, loc - 400): loc + 1]
            c = conf.loc[:ts].tail(400)
            v = float(vix.loc[:ts].Close.iloc[-1])
            sig = build_signal(hist, c, lv, v, market_open=True, step=inst["step"])
            if sig["side"] in ("PE", "CE"):
                dirn = 1 if sig["side"] == "CE" else -1
                entry = float(bars.Open.iloc[i + 1])
                risk = sig["stop_pts"]
                pos = {"side": sig["side"], "dir": dirn, "entry": entry, "risk": risk,
                       "stop": entry - dirn * risk, "tgt": entry + dirn * risk * target_r}
    return pd.DataFrame(trades), len(dates)


def summarise(t, ndays):
    if t.empty:
        return {"days": ndays, "trades": 0}
    w, lo = t[t.r > 0], t[t.r <= 0]
    return {"days": ndays, "trades": len(t), "win_rate_pct": round(len(w) / len(t) * 100, 1),
            "avg_win_R": round(float(w.r.mean()), 2) if len(w) else 0, "avg_loss_R": round(float(lo.r.mean()), 2) if len(lo) else 0,
            "expectancy_R": round(float(t.r.mean()), 3), "total_R": round(float(t.r.sum()), 2),
            "exits": {k: int(v) for k, v in t.exit.value_counts().items()}, "pe": int((t.side == "PE").sum()), "ce": int((t.side == "CE").sum())}


if __name__ == "__main__":
    key = sys.argv[1] if len(sys.argv) > 1 else "nifty"
    days = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    t, n = run(key, days)
    print(key, summarise(t, n))
