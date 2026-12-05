"""All HTTP endpoints."""
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from ..core import paths
from ..core import settings as S
from ..data import providers
from ..engine import registry
from ..engine.runner import TIMEFRAMES, clean

router = APIRouter()


def _runner(key: str):
    try:
        return registry.get(key)
    except registry.UnknownMarket:
        raise HTTPException(404, f"unknown market '{key}'")


# ------------------------------------------------------------------ pages
@router.get("/")
def index():
    return FileResponse(paths.WEB / "index.html")


@router.get("/settings")
def settings_page():
    return FileResponse(paths.WEB / "settings.html")


# ------------------------------------------------------------------ markets
@router.get("/api/markets")
def markets():
    out = []
    for k, inst in S.all_instruments().items():
        r = registry.peek(k)
        s = r.snap if r else None
        out.append({"key": k, "name": inst["name"], "symbol": inst["symbol"], "options": inst["options"],
                    "custom": inst["custom"], "running": bool(r and r.running),
                    "price": s["price"] if s else None, "chg_pct": s["chg_pct"] if s else None,
                    "signal": s["signal"]["side"] if s else None, "error": r.error if r else None})
    return out


@router.post("/api/markets/{key}/start")
def start(key: str):
    _runner(key).start()
    return {"key": key, "running": True}


@router.post("/api/markets/{key}/stop")
def stop(key: str):
    _runner(key).stop()
    return {"key": key, "running": False}


@router.get("/api/state")
def state(key: str = "nifty"):
    r = _runner(key)
    cfg = S.get()
    with r.lock:
        return JSONResponse({"key": key, "ready": r.snap is not None, "running": r.running, "error": r.error,
                             "updated": r.updated, "cycles": r.cycles, "snap": r.snap, "signal_log": list(r.log)[::-1],
                             "dashboard_name": cfg["dashboard_name"], "tick_seconds": cfg["tick_seconds"]})


@router.get("/api/candles")
def candles(key: str = "nifty", tf: str = "5m"):
    if tf not in TIMEFRAMES:
        raise HTTPException(422, f"timeframe must be one of {list(TIMEFRAMES)}")
    r = _runner(key)
    if not r.running and not r.snap:
        return {"tf": tf, "candles": [], "live": False, "source": "none", "note": "Start this market to load candles."}
    try:
        return JSONResponse(clean(r.candles(tf)))
    except Exception as e:
        raise HTTPException(502, f"data source error: {e}")


# ------------------------------------------------------------------ settings
def _settings_payload() -> dict:
    s = S.get()
    s["instruments"] = {k: {"name": v["name"], "symbol": v["symbol"], "lot": v["lot"], "step": v["step"],
                            "options": v["options"], "custom": v["custom"], "confirm": v["confirm"]}
                        for k, v in S.all_instruments().items()}
    s["providers"] = [{"id": p.id, "name": p.name, "needs_key": p.needs_key, "capabilities": p.capabilities,
                       "active": p.id == s["provider"]} for p in providers.PROVIDERS.values()]
    s["planned_providers"] = providers.PLANNED
    s["timeframes"] = list(TIMEFRAMES)
    return s


@router.get("/api/settings")
def get_settings():
    return _settings_payload()


@router.post("/api/settings")
def post_settings(patch: dict):
    try:
        S.update(patch, valid_providers=set(providers.PROVIDERS))
    except ValueError as e:
        raise HTTPException(422, str(e))
    for r in registry.all_running():          # recalculate instantly from data already in memory
        r.recompute()
    return _settings_payload()


@router.post("/api/instruments")
def add_instrument(body: dict):
    try:
        key = S.add_instrument(body.get("symbol"), body.get("name"), body.get("lot", 0), body.get("step", 50), body.get("confirm", "nifty"))
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"key": key}


@router.delete("/api/instruments/{key}")
def delete_instrument(key: str):
    registry.drop(key)
    try:
        S.remove_instrument(key)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"removed": key}


@router.post("/api/providers/{pid}/check")
def check_provider(pid: str, body: dict):
    if pid not in providers.PROVIDERS:
        raise HTTPException(404, "unknown provider")
    symbol = str(body.get("symbol") or "^NSEI").strip()
    if not S.SYMBOL_RE.match(symbol):
        raise HTTPException(422, "invalid symbol")
    return providers.PROVIDERS[pid].check(symbol)
