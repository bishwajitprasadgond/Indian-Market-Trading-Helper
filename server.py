"""Continuous-running engine + API.   python server.py   ->   http://127.0.0.1:8000

One Runner (background thread) per instrument. Start/stop them from the UI or via the API.
"""
import logging
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse

import analysis as A
import config as C
import feed
import settings as S

log = logging.getLogger("engine")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def _clean(o):
    """Make numpy/pandas values JSON safe."""
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


class Runner:
    def __init__(self, key: str):
        self.key, self.inst = key, C.INSTRUMENTS[key]
        self.lock = threading.Lock()          # guards the published snapshot
        self.build_lock = threading.Lock()    # serialises analysis runs (cycle vs settings edits)
        self.stop_evt = threading.Event()
        self.thread: threading.Thread | None = None
        self.snap = None
        self.error = None
        self.updated = None
        self.cycles = 0
        self.log = deque(maxlen=200)
        self._data = None
        self._model, self._model_ts = None, 0.0

    # -------------------------------------------------------------- lifecycle
    @property
    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive() and not self.stop_evt.is_set())

    def start(self):
        if self.running:
            return
        self.stop_evt = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True, name=f"engine-{self.key}")
        self.thread.start()

    def stop(self):
        self.stop_evt.set()

    def _loop(self):
        fails = 0
        while not self.stop_evt.is_set():
            try:
                is_open = self.cycle()
                fails = 0
                wait = C.POLL_SECONDS_OPEN if is_open else C.POLL_SECONDS_CLOSED
            except Exception as e:
                fails += 1
                log.exception("[%s] cycle failed", self.key)
                with self.lock:
                    self.error = f"{type(e).__name__}: {e}"
                wait = min(15 * 2 ** fails, 300)       # exponential backoff
            self.stop_evt.wait(wait)

    # -------------------------------------------------------------- one analysis cycle
    def cycle(self) -> bool:
        """Fetch fresh data, then rebuild the snapshot."""
        inst = self.inst
        d = feed.fetch_all(inst["symbol"], C.INSTRUMENTS[inst["confirm"]]["symbol"], C.VIX_SYMBOL)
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
        conf_key = inst["confirm"]
        with self.lock:
            d = self._data
        main, conf, vix, daily = d["main"], d["confirm"], d["vix"], d["daily"]
        last = main.index[-1]
        today = last.date()
        is_open = A.market_is_open(last)
        session_over = (not is_open) and last.time() >= A.dtime(15, 20)
        lv = A.pivots(daily, today, include_today=session_over)
        lv["applies_to"] = "next session" if session_over else "today"
        vix_now = float(vix.Close.iloc[-1])
        sig = A.build_signal(main, conf, lv, vix_now, market_open=is_open, step=inst["step"],
                             stop_override=mk["stop_pts"])

        sizing = None
        expiry = C.next_expiry(inst, today)
        if inst["options"] and expiry and mk["lot_size"] > 0:
            sizing = A.size_trade(sig["spot"], vix_now, sig["stop_pts"], inst, expiry, capital=cfg["capital"],
                                  max_risk=cfg["max_risk"], lot=mk["lot_size"], lots=mk["lots"])

        if self._model is None or time.time() - self._model_ts > C.MODEL_RETRAIN_SECONDS:
            self._model, self._model_ts = A.train_model(main, conf, vix), time.time()
            m = self._model
            log.info("[%s] model retrained: auc=%.3f acc=%.3f base=%.3f edge=%s", self.key,
                     m["oos_auc"], m["oos_accuracy"], m["baseline"], m["has_edge"])
        else:   # cheap refresh of the live probability with the existing model
            f = A.make_features(main, conf, vix)[A.FEATURES].iloc[[-1]].fillna(0)
            self._model["p_up_raw"] = float(self._model["model"].predict_proba(f)[:, 1][0])
        fc = A.forecast(main, conf, vix, daily, self._model)

        day = main[main.index.date == today]
        chart = [{"t": ts.strftime("%Y-%m-%d %H:%M"), "o": r.Open, "h": r.High, "l": r.Low, "c": r.Close}
                 for ts, r in day.iterrows()]
        prev_close = float(daily.Close[daily.index.date < today].iloc[-1])
        vprev = vix.Close[vix.index.date < today]
        snap = {
            "key": self.key, "name": inst["name"], "has_options": sizing is not None,
            "asof": last.strftime("%Y-%m-%d %H:%M IST"), "market_open": is_open,
            "price": sig["spot"], "chg": sig["spot"] - prev_close, "chg_pct": (sig["spot"] / prev_close - 1) * 100,
            "confirm_name": C.INSTRUMENTS[conf_key]["name"], "confirm": float(conf.Close.iloc[-1]),
            "confirm_chg_pct": sig["bank_chg_pct"],
            "vix": vix_now, "vix_chg": vix_now - float(vprev.iloc[-1]) if len(vprev) else 0.0,
            "day_high": float(day.High.max()), "day_low": float(day.Low.min()),
            "levels": lv, "signal": sig, "sizing": sizing, "forecast": fc, "chart": chart,
            "config": {"capital": cfg["capital"], "risk_pct": cfg["risk_pct"], "daily_loss_pct": cfg["daily_loss_pct"],
                       "lot": mk["lot_size"], "lots": mk["lots"], "stop_override": mk["stop_pts"],
                       "expiry": str(expiry) if expiry else None,
                       "max_risk": cfg["max_risk"], "max_daily": cfg["max_daily"]},
        }
        with self.lock:
            self.snap, self.error = _clean(snap), None
            self.updated = A.now_ist().strftime("%H:%M:%S")
            self.cycles += 1
            if not self.log or self.log[-1]["side"] != sig["side"]:
                self.log.append({"time": snap["asof"], "side": sig["side"], "spot": round(sig["spot"], 1),
                                 "why": "; ".join(sig["reasons"])})
        return is_open


RUNNERS = {k: Runner(k) for k in C.INSTRUMENTS}


@asynccontextmanager
async def lifespan(_app):
    for k in C.AUTOSTART:
        RUNNERS[k].start()
    yield
    for r in RUNNERS.values():
        r.stop()


app = FastAPI(title="F&O desk", lifespan=lifespan)


def _get(key: str) -> Runner:
    if key not in RUNNERS:
        raise HTTPException(404, f"unknown market '{key}'")
    return RUNNERS[key]


@app.get("/")
def index():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/api/markets")
def markets():
    out = []
    for k, r in RUNNERS.items():
        s = r.snap
        out.append({"key": k, "name": r.inst["name"], "options": r.inst["options"], "running": r.running,
                    "price": s["price"] if s else None, "chg_pct": s["chg_pct"] if s else None,
                    "signal": s["signal"]["side"] if s else None, "error": r.error})
    return out


@app.post("/api/markets/{key}/start")
def start(key: str):
    _get(key).start()
    return {"key": key, "running": True}


@app.post("/api/markets/{key}/stop")
def stop(key: str):
    _get(key).stop()
    return {"key": key, "running": False}


@app.get("/api/settings")
def get_settings():
    return S.get()


@app.post("/api/settings")
def post_settings(patch: dict):
    try:
        new = S.update(patch)
    except ValueError as e:
        raise HTTPException(422, str(e))
    for r in RUNNERS.values():          # recalculate instantly from data already in memory
        r.recompute()
    return new


@app.get("/api/state")
def state(key: str = "nifty"):
    r = _get(key)
    with r.lock:
        return JSONResponse({"key": key, "ready": r.snap is not None, "running": r.running, "error": r.error,
                             "updated": r.updated, "cycles": r.cycles, "snap": r.snap, "signal_log": list(r.log)[::-1]})


if __name__ == "__main__":
    uvicorn.run(app, host=C.HOST, port=C.PORT, log_level="warning")
