"""Holds the Runners, creating each one the first time it is asked for."""
import threading

from ..core import config as C
from ..core import settings as S
from .runner import Runner

_runners = {}
_lock = threading.Lock()


class UnknownMarket(KeyError):
    pass


def get(key: str) -> Runner:
    with _lock:
        if key not in S.all_instruments():
            raise UnknownMarket(key)
        if key not in _runners:
            _runners[key] = Runner(key)
        return _runners[key]


def peek(key: str):
    """The Runner if it exists, else None. Never creates one."""
    return _runners.get(key)


def all_running() -> list:
    return list(_runners.values())


def drop(key: str):
    with _lock:
        r = _runners.pop(key, None)
    if r:
        r.stop()


def start_autostart():
    for k in C.AUTOSTART:
        get(k).start()


def stop_all():
    for r in list(_runners.values()):
        r.stop()
