"""Support and resistance levels."""
import pandas as pd


def pivots(daily: pd.DataFrame, today, include_today: bool = False) -> dict:
    """Classic pivots from the most recent *completed* session.
    include_today=True once today's session is over (levels then apply to the NEXT session)."""
    d = daily[daily.index.date <= today] if include_today else daily[daily.index.date < today]
    p = d.iloc[-1]
    h, l, c = float(p.High), float(p.Low), float(p.Close)
    pv = (h + l + c) / 3
    return {
        "date": str(d.index[-1].date()),
        "R2": pv + (h - l), "R1": 2 * pv - l, "PIVOT": pv, "S1": 2 * pv - h, "S2": pv - (h - l),
        "prev_high": h, "prev_low": l, "prev_close": c,
    }
