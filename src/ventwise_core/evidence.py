"""Turn raw readings into trustworthy values, with reasons and expiry times."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import isfinite

from .constants import FUTURE_SKEW, MAX_AGE, PLAUSIBLE_RANGE
from .model import Reading, Signal

OK = "ok"
MISSING = "missing"
UNAVAILABLE = "unavailable"
STALE = "stale"
FUTURE = "future"
INVALID = "invalid"


@dataclass(frozen=True, slots=True)
class Evidence:
    signal: Signal
    status: str
    value: float | str | None = None
    # When this evidence stops being usable; the engine wakes up then.
    expires_at: datetime | None = None

    @property
    def ok(self) -> bool:
        return self.status == OK

    @property
    def bad(self) -> bool:
        """Provided but unusable (as opposed to simply not configured)."""

        return self.status not in (OK, MISSING)


def evaluate(reading: Reading | None, signal: Signal, now: datetime) -> Evidence:
    if reading is None:
        return Evidence(signal, MISSING)
    if not reading.available or reading.value is None:
        return Evidence(signal, UNAVAILABLE)
    confirmed = reading.confirmed_at
    if confirmed - now > FUTURE_SKEW:
        return Evidence(signal, FUTURE)
    expires_at = confirmed + MAX_AGE[signal]
    if now >= expires_at:
        return Evidence(signal, STALE)
    value = reading.value
    if signal is not Signal.WEATHER:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
            return Evidence(signal, INVALID)
        low, high = PLAUSIBLE_RANGE[signal]
        if not low <= float(value) <= high:
            return Evidence(signal, INVALID)
        value = float(value)
    elif not isinstance(value, str) or not value:
        return Evidence(signal, INVALID)
    return Evidence(signal, OK, value, expires_at)
