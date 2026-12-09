"""Schedule explicitly enabled polling and pass observations to storage."""

from dataclasses import replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .database import SQLiteStore
from .vehicle_source import VehicleSource

LONDON = ZoneInfo("Europe/London")
FUTURE_TOLERANCE = timedelta(seconds=5)


def london_day(now: datetime) -> str:
    """Return the local calendar date used for manual sessions."""
    return now.astimezone(LONDON).date().isoformat()


def monitoring_active(enabled_day: str | None, now: datetime) -> bool:
    """Allow polling only during an explicitly enabled London day."""
    return enabled_day == london_day(now) and 9 <= now.astimezone(LONDON).hour < 18


def poll_once(source: VehicleSource, store: SQLiteStore, clock) -> None:
    """Read a vehicle sample and update health before processing transitions."""
    sample = source.read()
    now = clock()
    if (sample is None or sample.observed_at.utcoffset() is None
            or sample.observed_at - now > FUTURE_TOLERANCE
            or now - sample.observed_at >= store.stale_after):
        store.record_poll_health(False, now)
        return
    if sample.observed_at > now:
        sample = replace(sample, observed_at=now)
    store.record_poll_health(True, now)
    store.process(sample, now, live=True)
