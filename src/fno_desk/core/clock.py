"""Time helpers: India Standard Time and NSE session hours."""
from datetime import datetime, time as dtime

import pandas as pd

IST = "Asia/Kolkata"
OPEN, CLOSE = dtime(9, 15), dtime(15, 30)


def now_ist() -> datetime:
    return pd.Timestamp.now(tz=IST).to_pydatetime()


def market_is_open(last_bar: pd.Timestamp) -> bool:
    """Inside session hours on a weekday AND the newest bar is recent (a stale feed counts as closed).
    Exchange holidays are not known, so a holiday shows as closed only once the feed goes stale."""
    n = pd.Timestamp.now(tz=IST)
    in_hours = n.weekday() < 5 and OPEN <= n.time() <= CLOSE
    return bool(in_hours and (n - last_bar) < pd.Timedelta(minutes=20))
