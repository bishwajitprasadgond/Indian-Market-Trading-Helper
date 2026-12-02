"""User-editable settings, saved to settings.json and read by the engine on every cycle."""
import copy
import json
import threading
from pathlib import Path

import config as C

FILE = Path(__file__).with_name("settings.json")
_lock = threading.Lock()
_state: dict | None = None

# (lower, upper) bounds for every editable value
LIMITS = {
    "capital": (1_000, 100_000_000),
    "risk_pct": (0.1, 100),
    "daily_loss_pct": (0.1, 100),
    "lot_size": (0, 100_000),     # 0 = not applicable (analysis-only markets)
    "lots": (1, 1_000),
    "stop_pts": (0, 5_000),       # 0 = automatic
}


def _defaults() -> dict:
    return {
        "capital": C.CAPITAL,
        "risk_pct": C.RISK_PCT,
        "daily_loss_pct": C.DAILY_LOSS_PCT,
        "markets": {k: {"lot_size": i["lot"], "lots": 1, "stop_pts": 0} for k, i in C.INSTRUMENTS.items()},
    }


def _load() -> None:
    """Defaults, overridden by settings.json where present. A corrupt file falls back to defaults."""
    global _state
    base = _defaults()
    if FILE.exists():
        try:
            saved = json.loads(FILE.read_text(encoding="utf-8"))
            for k in ("capital", "risk_pct", "daily_loss_pct"):
                if k in saved:
                    base[k] = saved[k]
            for key, vals in saved.get("markets", {}).items():
                if key in base["markets"]:
                    base["markets"][key].update({f: vals[f] for f in vals if f in base["markets"][key]})
        except (ValueError, TypeError, KeyError):
            pass
    _state = base


def _check(name: str, value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    lo, hi = LIMITS[name]
    if not lo <= value <= hi:
        raise ValueError(f"{name} must be between {lo:g} and {hi:,g}")
    return int(value) if name in ("lot_size", "lots") else float(value)


def get() -> dict:
    """Current settings plus derived budget figures."""
    with _lock:
        if _state is None:
            _load()
        s = copy.deepcopy(_state)
    s["max_risk"] = s["capital"] * s["risk_pct"] / 100
    s["max_daily"] = s["capital"] * s["daily_loss_pct"] / 100
    return s


def update(patch: dict) -> dict:
    """Validate and apply a partial update, then save. Raises ValueError on bad input."""
    global _state
    with _lock:
        if _state is None:
            _load()
        new = copy.deepcopy(_state)
        for k in ("capital", "risk_pct", "daily_loss_pct"):
            if k in patch:
                new[k] = _check(k, patch[k])
        for key, fields in (patch.get("markets") or {}).items():
            if key not in new["markets"]:
                raise ValueError(f"unknown market '{key}'")
            for f, v in fields.items():
                if f not in LIMITS or f in ("capital", "risk_pct", "daily_loss_pct"):
                    raise ValueError(f"unknown field '{f}'")
                new["markets"][key][f] = _check(f, v)
        _state = new
        FILE.write_text(json.dumps(_state, indent=2), encoding="utf-8")
    return get()
