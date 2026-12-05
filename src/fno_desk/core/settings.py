"""User settings, saved to data/settings.json: trade inputs, dashboard options and custom markets.

Every value is validated here, so neither the page nor a stray API call can store nonsense.
"""
import copy
import json
import re
import threading

from . import config as C
from . import paths

FILE = paths.DATA / "settings.json"
_lock = threading.RLock()
_state = None

NUM = {   # name: (low, high)
    "capital": (1_000, 100_000_000), "risk_pct": (0.1, 100), "daily_loss_pct": (0.1, 100),
    "poll_open": (5, 600), "poll_closed": (60, 3_600), "tick_seconds": (2, 60),
}
MARKET = {"lot_size": (0, 100_000), "lots": (1, 1_000), "stop_pts": (0, 5_000)}
INTS = {"lot_size", "lots", "poll_open", "poll_closed", "tick_seconds"}
MAX_CUSTOM = 12
SYMBOL_RE = re.compile(r"^[A-Za-z0-9^.&_=-]{1,25}$")


def _num(name, value, lo, hi):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    if not lo <= value <= hi:
        raise ValueError(f"{name} must be between {lo:g} and {hi:,g}")
    if name in INTS:
        if value != int(value):
            raise ValueError(f"{name} must be a whole number")
        return int(value)
    return float(value)


def _is_num(v, lo, hi):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi


def _valid_custom(i) -> bool:
    try:
        return (isinstance(i["name"], str) and SYMBOL_RE.match(i["symbol"]) is not None and _is_num(i["lot"], 0, 100_000)
                and _is_num(i["step"], 0.01, 100_000) and i["confirm"] in C.INSTRUMENTS)
    except (KeyError, TypeError):
        return False


def _ensure():
    if _state is None:
        _load()


def _load():
    global _state
    st = {"dashboard_name": "NIFTY Desk", "provider": "yahoo", "capital": C.CAPITAL, "risk_pct": C.RISK_PCT,
          "daily_loss_pct": C.DAILY_LOSS_PCT, "poll_open": C.POLL_SECONDS_OPEN, "poll_closed": C.POLL_SECONDS_CLOSED,
          "tick_seconds": 3, "custom": {}, "markets": {}}
    saved = {}
    if FILE.exists():
        try:
            saved = json.loads(FILE.read_text(encoding="utf-8"))
            if not isinstance(saved, dict):
                saved = {}
        except ValueError:                # corrupt file: fall back to defaults
            saved = {}
    for k in ("dashboard_name", "provider"):
        if isinstance(saved.get(k), str) and saved[k].strip():
            st[k] = saved[k].strip()[:40]
    for k, (lo, hi) in NUM.items():
        if _is_num(saved.get(k), lo, hi):
            st[k] = saved[k]
    for key, inst in (saved.get("custom") or {}).items():
        if _valid_custom(inst):
            st["custom"][key] = inst
    _state = st
    _fill_markets(saved.get("markets") or {})


def _fill_markets(saved_markets: dict):
    for key, inst in all_instruments().items():
        base = {"lot_size": inst["lot"], "lots": 1, "stop_pts": 0}
        for f, (lo, hi) in MARKET.items():
            v = (saved_markets.get(key) or {}).get(f)
            if _is_num(v, lo, hi):
                base[f] = int(v) if f in INTS else float(v)
        _state["markets"][key] = base


def _save():
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(_state, indent=2), encoding="utf-8")


def all_instruments() -> dict:
    """Built-in markets from config.py plus the custom ones saved here."""
    with _lock:
        _ensure()
        out = {k: dict(v, custom=False) for k, v in C.INSTRUMENTS.items()}
        for k, v in _state["custom"].items():
            out[k] = {"name": v["name"], "symbol": v["symbol"], "confirm": v["confirm"], "lot": v["lot"],
                      "step": v["step"], "expiry": ("monthly", 1) if v["lot"] > 0 else None,
                      "options": v["lot"] > 0, "custom": True}
        return out


def instrument(key: str) -> dict:
    return all_instruments()[key]


def get() -> dict:
    with _lock:
        _ensure()
        s = copy.deepcopy(_state)
    s["max_risk"] = s["capital"] * s["risk_pct"] / 100
    s["max_daily"] = s["capital"] * s["daily_loss_pct"] / 100
    return s


def update(patch: dict, valid_providers=None) -> dict:
    """Validate and apply a partial update, then save. Raises ValueError on bad input.
    `valid_providers` (ids) is supplied by the caller so this module stays independent of the data layer."""
    global _state
    with _lock:
        _ensure()
        new = copy.deepcopy(_state)
        for k, (lo, hi) in NUM.items():
            if k in patch:
                new[k] = _num(k, patch[k], lo, hi)
        if "dashboard_name" in patch:
            name = patch["dashboard_name"]
            if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40:
                raise ValueError("dashboard_name must be 1 to 40 characters")
            new["dashboard_name"] = name.strip()
        if "provider" in patch:
            if valid_providers is not None and patch["provider"] not in valid_providers:
                raise ValueError(f"unknown data provider '{patch['provider']}'")
            new["provider"] = patch["provider"]
        for key, fields in (patch.get("markets") or {}).items():
            if key not in new["markets"]:
                raise ValueError(f"unknown market '{key}'")
            for f, v in fields.items():
                if f not in MARKET:
                    raise ValueError(f"unknown field '{f}'")
                new["markets"][key][f] = _num(f, v, *MARKET[f])
        _state = new
        _save()
    return get()


def add_instrument(symbol, name, lot, step, confirm) -> str:
    symbol = (symbol or "").strip()
    if not SYMBOL_RE.match(symbol):
        raise ValueError("symbol: use letters, digits and ^ . & _ = - only (max 25 characters)")
    name = (name or symbol).strip()[:30]
    lot = _num("lot_size", lot, 0, 100_000)
    if isinstance(step, bool) or not isinstance(step, (int, float)) or not 0.01 <= step <= 100_000:
        raise ValueError("strike step must be a positive number")
    if confirm not in C.INSTRUMENTS:
        raise ValueError("confirmation index must be one of the built-in markets")
    key = re.sub(r"[^a-z0-9]", "", re.sub(r"\.(ns|bo)$", "", symbol.lower()))
    if not key:
        raise ValueError("symbol has no usable letters or digits")
    with _lock:
        _ensure()
        if key in all_instruments():
            raise ValueError(f"'{key}' already exists")
        if len(_state["custom"]) >= MAX_CUSTOM:
            raise ValueError(f"at most {MAX_CUSTOM} custom instruments")
        _state["custom"][key] = {"name": name, "symbol": symbol, "lot": lot, "step": float(step), "confirm": confirm}
        _state["markets"][key] = {"lot_size": lot, "lots": 1, "stop_pts": 0}
        _save()
    return key


def remove_instrument(key: str):
    with _lock:
        _ensure()
        if key not in _state["custom"]:
            raise ValueError("only custom instruments can be removed")
        del _state["custom"][key]
        _state["markets"].pop(key, None)
        _save()
