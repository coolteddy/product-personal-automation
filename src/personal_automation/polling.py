"""Process an explicitly requested vehicle poll and pass observations to storage."""

from dataclasses import replace
from datetime import timedelta

from .database import SQLiteStore
from .tesla_auth import TeslaAuthError
from .vehicle_source import VehicleSource

FUTURE_TOLERANCE = timedelta(seconds=5)


def poll_once(source: VehicleSource, store: SQLiteStore, clock) -> None:
    """Read a vehicle sample and update health before processing transitions."""
    try:
        sample = source.read()
    except TeslaAuthError as error:
        store.record_authentication(error.status, clock())
        return
    now = clock()
    if sample is not None or getattr(source, "authentication_ok", False):
        store.record_authentication("ok", now)
    elif store.authentication_status()["status"] not in {"ok", "unchecked"}:
        # A network failure cannot establish that an earlier login failure recovered.
        return
    if (sample is None or sample.observed_at.utcoffset() is None
            or sample.observed_at - now > FUTURE_TOLERANCE
            or now - sample.observed_at >= store.stale_after):
        store.record_poll_health(False, now)
        return
    if sample.observed_at > now:
        sample = replace(sample, observed_at=now)
    store.record_poll_health(True, now)
    store.process(sample, now, live=True)
