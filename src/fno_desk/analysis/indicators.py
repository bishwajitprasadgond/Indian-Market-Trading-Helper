"""Technical indicators."""
import numpy as np
import pandas as pd


def rsi(s: pd.Series, n: int = 14) -> pd.Series:
    d = s.diff()
    up, dn = d.clip(lower=0).ewm(alpha=1 / n).mean(), (-d.clip(upper=0)).ewm(alpha=1 / n).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def atr(df: pd.DataFrame, n: int = 14) -> float:
    """Typical bar range. Uses the median (x1.25 to match a mean), because Yahoo index feeds
    occasionally carry a one-off spike bar (e.g. a closing-auction print) that wrecks a plain average."""
    pc = df.Close.shift()
    tr = pd.concat([df.High - df.Low, (df.High - pc).abs(), (df.Low - pc).abs()], axis=1).max(axis=1)
    return float(tr.tail(max(n, 50)).median() * 1.25)
