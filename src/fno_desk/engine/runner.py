"""One Runner per market: a fetch/analyse thread and a live-price sampling thread."""
import logging
import threading
import time
from collections import deque

import numpy as np
import pandas as pd

from ..analysis import forecast as fcast
from ..analysis.levels import pivots
from ..analysis.signal import build_signal
from ..analysis.sizing import size_trade
from ..core import config as C
from ..core import settings as S
from ..core.clock import IST, dtime, market_is_open, now_ist
from ..data import feed, providers

log = logging.getLogger("engine")

TIMEFRAMES = {"5s": 5, "15s": 15, "30s": 30, "1m": 60, "2m": 120, "3m": 180, "5m": 300}
SUB_MINUTE = {"5s", "15s", "30s"}


def clean(o):
    """Make numpy/pandas values JSON safe (NaN and infinity become null)."""
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def _candles(df: pd.DataFrame):
    return [{"t": ts.strftime("%Y-%m-%d %H:%M:%S"), "o": float(r.Open), "h": float(r.High), "l": float(r.Low), "c": float(r.Close)}
            for ts, r in df.iterrows()]


class Runner:
    def __init__(self, key: str):
        self.key = key
        self.lock = threading.Lock()          # guards the published snapshot
        self.build_lock = threading.Lock()    # serialises analysis runs (cycle vs settings edits)
        self.stop_evt = threading.Event()
        self.thread = None
        self.tick_thread = None
        self.snap = None
        self.error = None
        self.updated = None
        self.cycles = 0
        self.log = deque(maxlen=200)
        self.ticks = deque(maxlen=30_000)     # (epoch_seconds, price)
        self._data = None
        self._model, self._model_ts = None, 0.0

    @property
    def inst(self) -> dict:
        return S.instrument(self.key)

    # -------------------------------------------------------------- lifecycle
    @property
    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive() and not self.stop_evt.is_set())

    def start(self):
        if self.running:
            return
        self.stop_evt = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True, name=f"engine-{self.key}")
        self.tick_thread = threading.Thread(target=self._tick_loop, daemon=True, name=f"ticks-{self.key}")
        self.thread.start()
        self.tick_thread.start()

    def stop(self):
        self.stop_evt.set()

    def _loop(self):
        fails = 0
        while not self.stop_evt.is_set():
            cfg = S.get()
            try:
                is_open = self.cycle()
                fails = 0
                wait = cfg["poll_open"] if is_open else cfg["poll_closed"]
            except Exception as e:
                fails += 1
                log.exception("[%s] cycle failed", self.key)
                with self.lock:
                    self.error = f"{type(e).__name__}: {e}"
                wait = min(15 * 2 ** fails, 300)       # exponential backoff
            self.stop_evt.wait(wait)

    def _tick_loop(self):
        """While the market is open, sample the live price every few seconds. Sub-minute candles come from this."""
        while not self.stop_evt.is_set():
            wait = S.get()["tick_seconds"]
            snap = self.snap
            if snap and snap.get("market_open"):
                try:
                    got = providers.active().last_price(self.inst["symbol"])
                    if got:
                        self.ticks.append((time.time(), got[0]))
                except Exception:
                    pass                                # a missed tick is fine; the next one will land
            else:
                wait = 15
            self.stop_evt.wait(wait)

    # -------------------------------------------------------------- one analysis cycle
    def cycle(self) -> bool:
        """Fetch fresh data, then rebuild the snapshot."""
        inst = self.inst
        conf = S.instrument(inst["confirm"])
        d = feed.fetch_all(inst["symbol"], conf["symbol"], C.VIX_SYMBOL)
        with self.lock:
            self._data = d
        with self.build_lock:
            return self.build()

    def recompute(self):
        """Rebuild from the data already loaded (used when the user edits settings). No network call."""
        with self.build_lock:
            if self._data is None:
                return
            try:
                self.build()
            except Exception as e:
                log.exception("[%s] recompute failed", self.key)
                with self.lock:
                    self.error = f"{type(e).__name__}: {e}"

    def build(self) -> bool:
        inst, cfg = self.inst, S.get()
        mk = cfg["markets"][self.key]
        conf_inst = S.instrument(inst["confirm"])
        with self.lock:
            d = self._data
        main, conf, vix, daily = d["main"], d["confirm"], d["vix"], d["daily"]
        last = main.index[-1]
        today = last.date()
        is_open = market_is_open(last)
        session_over = (not is_open) and last.time() >= dtime(15, 20)
        lv = pivots(daily, today, include_today=session_over)
        lv["applies_to"] = "next session" if session_over else "today"
        vix_now = float(vix.Close.iloc[-1])

        if self._model is None or time.time() - self._model_ts > C.MODEL_RETRAIN_SECONDS:
            self._model, self._model_ts = fcast.train_model(main, conf, vix), time.time()
            m = self._model
            log.info("[%s] model retrained: auc=%.3f acc=%.3f base=%.3f edge=%s", self.key,
                     m["oos_auc"], m["oos_accuracy"], m["baseline"], m["has_edge"])
        else:   # cheap refresh of the live probability with the existing model
            f = fcast.make_features(main, conf, vix)[fcast.FEATURES].iloc[[-1]].fillna(0)
            self._model["p_up_raw"] = float(self._model["model"].predict_proba(f)[:, 1][0])
        fc = fcast.forecast(main, conf, vix, daily, self._model)

        sig = build_signal(main, conf, lv, vix_now, market_open=is_open, step=inst["step"],
                           stop_override=mk["stop_pts"], p_up=fc["p_up"])
        sizing = None
        expiry = C.next_expiry(inst, today)
        if inst["options"] and expiry and mk["lot_size"] > 0:
            sizing = size_trade(sig["spot"], vix_now, sig["stop_pts"], inst, expiry, capital=cfg["capital"],
                                max_risk=cfg["max_risk"], lot=mk["lot_size"], lots=mk["lots"])

        day = main[main.index.date == today]
        prev_close = float(daily.Close[daily.index.date < today].iloc[-1])
        vprev = vix.Close[vix.index.date < today]
        snap = {
            "key": self.key, "name": inst["name"], "symbol": inst["symbol"], "has_options": sizing is not None,
            "asof": last.strftime("%Y-%m-%d %H:%M IST"), "market_open": is_open,
            "price": sig["spot"], "chg": sig["spot"] - prev_close, "chg_pct": (sig["spot"] / prev_close - 1) * 100,
            "confirm_name": conf_inst["name"], "confirm": float(conf.Close.iloc[-1]),
            "confirm_chg_pct": sig["bank_chg_pct"],
            "vix": vix_now, "vix_chg": vix_now - float(vprev.iloc[-1]) if len(vprev) else 0.0,
            "day_high": float(day.High.max()), "day_low": float(day.Low.min()),
            "levels": lv, "signal": sig, "sizing": sizing, "forecast": fc,
            "config": {"capital": cfg["capital"], "risk_pct": cfg["risk_pct"], "daily_loss_pct": cfg["daily_loss_pct"],
                       "lot": mk["lot_size"], "lots": mk["lots"], "stop_override": mk["stop_pts"],
                       "expiry": str(expiry) if expiry else None, "max_risk": cfg["max_risk"], "max_daily": cfg["max_daily"]},
        }
        with self.lock:
            self.snap, self.error = clean(snap), None
            self.updated = now_ist().strftime("%H:%M:%S")
            self.cycles += 1
            if not self.log or self.log[-1]["side"] != sig["side"]:
                self.log.append({"time": snap["asof"], "side": sig["side"], "spot": round(sig["spot"], 1),
                                 "why": "; ".join(sig["reasons"])})
        return is_open

    # -------------------------------------------------------------- candles for any timeframe
    def candles(self, tf: str) -> dict:
        secs = TIMEFRAMES[tf]
        if tf in SUB_MINUTE:
            pts = list(self.ticks)
            if not pts:
                return {"tf": tf, "candles": [], "live": False, "source": "ticks",
                        "note": "Sub-minute candles are built from live price samples, which only exist while the market is open and this market is running."}
            s = pd.Series([p for _, p in pts], index=pd.to_datetime([t for t, _ in pts], unit="s", utc=True).tz_convert(IST))
            ohlc = s.resample(f"{secs}s").ohlc().dropna()
            ohlc.columns = ["Open", "High", "Low", "Close"]
            return {"tf": tf, "candles": _candles(ohlc.tail(240)), "live": True, "source": "ticks",
                    "note": "Built from price samples taken every few seconds; the data source updates about once a minute, so some candles are flat."}
        df = feed.minute_bars(self.inst["symbol"])
        day = df[df.index.date == df.index[-1].date()]
        if tf != "1m":
            day = day.resample(f"{secs // 60}min", origin="start_day", offset="9h15min").agg(
                {"Open": "first", "High": "max", "Low": "min", "Close": "last"}).dropna()
        return {"tf": tf, "candles": _candles(day), "live": bool(self.snap and self.snap.get("market_open")), "source": "bars", "note": ""}
