"""Market data via yfinance (delayed ~ a few minutes; NOT a tick feed).
Requests are cached briefly and serialised so several instruments can run without hammering Yahoo."""
import threading
import time
import pandas as pd
import yfinance as yf

IST = "Asia/Kolkata"
_cache: dict = {}
_lock = threading.Lock()


def _history(symbol: str, period: str, interval: str, ttl: float, retries: int = 3) -> pd.DataFrame:
    key = (symbol, period, interval)
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        last_err = None
        for attempt in range(retries):
            try:
                df = yf.Ticker(symbol).history(period=period, interval=interval, auto_adjust=False)
                if not df.empty:
                    df.index = df.index.tz_convert(IST) if df.index.tz else df.index.tz_localize(IST)
                    df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
                    _cache[key] = (time.time(), df)
                    return df
            except Exception as e:  # network / rate limit
                last_err = e
            time.sleep(1.5 * (attempt + 1))
        if hit:                      # stale data beats no data
            return hit[1]
        raise RuntimeError(f"No data for {symbol}: {last_err}")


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


def fetch_all(symbol: str, confirm_symbol: str, vix_symbol: str, fast_ttl: float = 20) -> dict:
    main = _history(symbol, "60d", "5m", fast_ttl)
    return {
        "main": main,
        "confirm": _history(confirm_symbol, "60d", "5m", fast_ttl),
        "vix": _history(vix_symbol, "60d", "5m", fast_ttl),
        "daily": _merge_daily(_history(symbol, "1y", "1d", 900), main),
    }
