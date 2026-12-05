"""Market-data providers. Yahoo Finance is the default and, today, the only one implemented.

To add another source (Groww, Kite, Angel One, ...): write a class with the same members as
YahooProvider (id, name, needs_key, capabilities, history, last_price, check), register it in
PROVIDERS, and it appears on the Settings page.
"""
import threading
import time

import pandas as pd
import yfinance as yf

from ..core import settings
from ..core.clock import IST


class YahooProvider:
    id = "yahoo"
    name = "Yahoo Finance"
    needs_key = False
    capabilities = [
        "Indices and stocks (NSE .NS, BSE .BO, global tickers)",
        "1-minute, 5-minute and daily history",
        "Quotes delayed by roughly a minute (not an exchange feed)",
        "No option chain, no order placement",
    ]

    def __init__(self):
        self._cache = {}
        self._lock = threading.Lock()

    def history(self, symbol: str, period: str, interval: str, ttl: float = 20.0, retries: int = 3) -> pd.DataFrame:
        """OHLCV bars in IST. Cached for `ttl` seconds; serialised so many markets don't hammer Yahoo."""
        key = (symbol, period, interval)
        with self._lock:
            hit = self._cache.get(key)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]
            last_err = None
            for attempt in range(retries):
                try:
                    df = yf.Ticker(symbol).history(period=period, interval=interval, auto_adjust=False)
                    if not df.empty:
                        df.index = df.index.tz_convert(IST) if df.index.tz else df.index.tz_localize(IST)
                        df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
                        self._cache[key] = (time.time(), df)
                        return df
                except Exception as e:      # network / rate limit
                    last_err = e
                time.sleep(1.5 * (attempt + 1))
            if hit:                          # stale data beats no data
                return hit[1]
            raise RuntimeError(f"No data for {symbol}: {last_err}")

    def last_price(self, symbol: str):
        """(price, bar_time) from the in-progress 1-minute bar. Uncached; used for live ticks."""
        df = yf.Ticker(symbol).history(period="1d", interval="1m", auto_adjust=False)
        if df.empty:
            return None
        df = df.dropna(subset=["Close"])
        ts = df.index[-1]
        return float(df.Close.iloc[-1]), (ts.tz_convert(IST) if ts.tz else ts.tz_localize(IST))

    def check(self, symbol: str) -> dict:
        """Validate a symbol and report what the feed gives for it."""
        t0 = time.time()
        try:
            df = self.history(symbol, "5d", "5m", ttl=0, retries=1)
        except Exception as e:
            return {"ok": False, "error": str(e)[:200]}
        return {"ok": True, "symbol": symbol, "bars": int(len(df)), "price": float(df.Close.iloc[-1]),
                "last_bar": df.index[-1].strftime("%Y-%m-%d %H:%M"), "latency_s": round(time.time() - t0, 2)}


PROVIDERS = {"yahoo": YahooProvider()}

# Shown on the Settings page so the roadmap is visible. None of these are connected.
PLANNED = [
    {"id": "groww", "name": "Groww Trade API", "gives": "Live quotes, option chain, orders", "needs_key": True},
    {"id": "kite", "name": "Zerodha Kite Connect", "gives": "Live ticks, option chain, orders", "needs_key": True},
    {"id": "angel", "name": "Angel One SmartAPI", "gives": "Live ticks, option chain, orders", "needs_key": True},
    {"id": "upstox", "name": "Upstox API", "gives": "Live quotes, option chain, orders", "needs_key": True},
    {"id": "dhan", "name": "Dhan API", "gives": "Live quotes, option chain, orders", "needs_key": True},
]


def active() -> YahooProvider:
    """The provider chosen on the Settings page (falls back to Yahoo)."""
    return PROVIDERS.get(settings.get()["provider"], PROVIDERS["yahoo"])
