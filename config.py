"""Settings for the F&O desk. Edit, restart, done."""
from datetime import date, timedelta
import calendar

CAPITAL = 10_000          # trading capital, INR
RISK_PCT = 1.0            # max loss per trade, % of capital
DAILY_LOSS_PCT = 2.0      # max loss per day, % of capital
RISK_FREE = 0.065         # for the Black-Scholes premium estimate

VIX_SYMBOL = "^INDIAVIX"

# ---------------------------------------------------------------------------
# Instruments you can analyse. Add your own by copying a block.
#   symbol   Yahoo Finance ticker of the index
#   confirm  key of another instrument used as the "confirmation" index
#   lot      contract lot size  -> VERIFY against NSE/BSE circulars, they change
#   step     strike interval (also rounds the stop distance)
#   expiry   ("weekly", weekday) or ("monthly", weekday); weekday 0=Mon .. 6=Sun
#   options  False = analysis only (no F&O contracts, e.g. sector indices)
# ---------------------------------------------------------------------------
INSTRUMENTS = {
    "nifty":      {"name": "NIFTY 50",        "symbol": "^NSEI",                "confirm": "banknifty", "lot": 65,  "step": 50,  "expiry": ("weekly", 1),  "options": True},
    "banknifty":  {"name": "Bank NIFTY",      "symbol": "^NSEBANK",             "confirm": "nifty",     "lot": 30,  "step": 100, "expiry": ("monthly", 1), "options": True},
    "sensex":     {"name": "SENSEX",          "symbol": "^BSESN",               "confirm": "nifty",     "lot": 20,  "step": 100, "expiry": ("weekly", 3),  "options": True},
    "finnifty":   {"name": "NIFTY Fin Svc",   "symbol": "NIFTY_FIN_SERVICE.NS", "confirm": "banknifty", "lot": 60,  "step": 50,  "expiry": ("monthly", 1), "options": True},
    "midcpnifty": {"name": "NIFTY Midcap Select", "symbol": "^NSEMDCP50",       "confirm": "nifty",     "lot": 120, "step": 25,  "expiry": ("monthly", 1), "options": True},
    "niftyit":    {"name": "NIFTY IT",        "symbol": "^CNXIT",               "confirm": "nifty",     "lot": 0,   "step": 100, "expiry": None,          "options": False},
}

AUTOSTART = ["nifty"]          # instruments analysed as soon as the server starts

POLL_SECONDS_OPEN = 30         # refresh interval while market is open
POLL_SECONDS_CLOSED = 300      # refresh interval while closed
MODEL_RETRAIN_SECONDS = 1800   # retrain forecast model every 30 min
HORIZON_BARS = 12              # forecast target: next 12 x 5m = 60 minutes
HOST, PORT = "127.0.0.1", 8000

MAX_RISK_INR = CAPITAL * RISK_PCT / 100
MAX_DAILY_LOSS_INR = CAPITAL * DAILY_LOSS_PCT / 100


def next_expiry(inst: dict, today: date | None = None) -> date | None:
    """Next expiry on/after today from the weekday rule. Holidays are NOT handled
    (NSE moves expiry to the previous trading day) - check the exchange calendar."""
    rule = inst.get("expiry")
    if not rule:
        return None
    today = today or date.today()
    kind, wd = rule
    if kind == "weekly":
        return today + timedelta(days=(wd - today.weekday()) % 7)
    for add in (0, 1):                                   # monthly: last `wd` of the month
        y, m = today.year, today.month + add
        if m > 12:
            y, m = y + 1, 1
        last = date(y, m, calendar.monthrange(y, m)[1])
        d = last - timedelta(days=(last.weekday() - wd) % 7)
        if d >= today:
            return d
