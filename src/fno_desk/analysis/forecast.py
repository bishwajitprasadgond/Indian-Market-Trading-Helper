"""60-minute direction model and volatility-based price ranges."""
import math

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.metrics import roc_auc_score

from ..core import config as C
from ..core.clock import now_ist
from .indicators import rsi

FEATURES = ["ret1", "ret3", "ret6", "ret12", "vol6", "vol36", "rsi", "dist_ema20", "ema_trend",
            "day_ret", "tod", "rel_bank", "vix", "vix_chg"]


def make_features(nifty: pd.DataFrame, bank: pd.DataFrame, vix: pd.DataFrame) -> pd.DataFrame:
    c = nifty.Close
    f = pd.DataFrame(index=nifty.index)
    r = np.log(c).diff()
    for k in (1, 3, 6, 12):
        f[f"ret{k}"] = np.log(c).diff(k)
    f["vol6"], f["vol36"] = r.rolling(6).std(), r.rolling(36).std()
    f["rsi"] = rsi(c)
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
    """Fit on the first 75% of history, score on the rest (time-ordered, never shuffled), then refit on everything."""
    f = make_features(nifty, bank, vix)
    live = f[FEATURES].iloc[[-1]]
    d = f.dropna(subset=FEATURES + ["target"])
    X, y = d[FEATURES], (d.target > 0).astype(int)
    cut = int(len(d) * 0.75)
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
    sig_bar = float(np.sqrt((r.tail(500) ** 2).ewm(span=60).mean().iloc[-1]))   # EWMA per-bar volatility
    cone = []
    for k in range(0, C.HORIZON_BARS + 1):
        s = spot * sig_bar * math.sqrt(k)
        cone.append({"k": k, "lo": spot - s, "hi": spot + s, "lo2": spot - 2 * s, "hi2": spot + 2 * s})

    # next-session range: blend implied (VIX) and realised daily volatility
    dr = np.log(daily.Close).diff().dropna()
    real_d = float(np.sqrt((dr.tail(120) ** 2).ewm(span=20).mean().iloc[-1]))
    impl_d = float(vix_df.Close.iloc[-1]) / 100 / math.sqrt(252)
    sig_d = 0.5 * real_d + 0.5 * impl_d
    close = float(daily.Close.iloc[-1])

    dc = daily.Close                                                            # trend regime from daily EMAs
    e10, e20, e50 = (dc.ewm(span=s).mean().iloc[-1] for s in (10, 20, 50))
    trend = "UP" if close > e20 > e50 else "DOWN" if close < e20 < e50 else "SIDEWAYS"

    p_raw = model_info["p_up_raw"]
    w = 0.6 if model_info["has_edge"] else 0.15       # shrink toward 50% unless the model showed out-of-sample skill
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
