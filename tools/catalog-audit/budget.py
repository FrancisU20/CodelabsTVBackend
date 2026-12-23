import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from math import inf

RESERVE_SECONDS = 5
MINIMUM_TRANSFER_SECONDS = 0.1
DEADLINE = ContextVar("deadline", default=inf)


class BudgetExpired(RuntimeError):
    pass


@contextmanager
def budget(seconds: float) -> Iterator[None]:
    token = DEADLINE.set(time.monotonic() + seconds - RESERVE_SECONDS)
    try:
        yield
    finally:
        DEADLINE.reset(token)


def remaining(limit: float = inf) -> float:
    available = DEADLINE.get() - time.monotonic()
    if available < MINIMUM_TRANSFER_SECONDS:
        raise BudgetExpired
    return min(limit, available)


def require(seconds: float = 0) -> None:
    if remaining() < seconds:
        raise BudgetExpired


def pause(seconds: float) -> None:
    require(seconds)
    time.sleep(seconds)
