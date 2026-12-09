"""Process an explicitly requested vehicle poll and pass observations to storage."""

from dataclasses import replace
from datetime import timedelta

from .database import SQLiteStore
from .vehicle_source import VehicleSource

FUTURE_TOLERANCE = timedelta(seconds=5)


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
