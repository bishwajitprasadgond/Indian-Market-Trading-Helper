"""Assembles the data one analysis cycle needs, from whichever provider is active."""
import pandas as pd

from . import providers


def _merge_daily(daily: pd.DataFrame, intraday: pd.DataFrame) -> pd.DataFrame:
    """The daily endpoint lags/misses the latest session and sometimes disagrees with
    the 5m data. Rebuild every day covered by intraday bars from those bars."""
    g = intraday.groupby(intraday.index.normalize())
    rebuilt = pd.DataFrame({"Open": g.Open.first(), "High": g.High.max(), "Low": g.Low.min(),
                            "Close": g.Close.last(), "Volume": g.Volume.sum()})
    rebuilt = rebuilt[g.size() > 20]          # drop partial/odd sessions
    base = daily[~daily.index.normalize().isin(rebuilt.index)].copy()
    base.index = base.index.normalize()
    return pd.concat([base, rebuilt]).sort_index()


def fetch_all(symbol: str, confirm_symbol: str, vix_symbol: str) -> dict:
    """5-minute bars for the market, its confirmation index and VIX, plus daily bars for pivots."""
    p = providers.active()
    main = p.history(symbol, "60d", "5m")
    return {
        "main": main,
        "confirm": p.history(confirm_symbol, "60d", "5m"),
        "vix": p.history(vix_symbol, "60d", "5m"),
        "daily": _merge_daily(p.history(symbol, "1y", "1d", ttl=900), main),
    }


def minute_bars(symbol: str) -> pd.DataFrame:
    """1-minute bars for the last few sessions (Yahoo keeps about 7 days)."""
    return providers.active().history(symbol, "5d", "1m", ttl=15)
