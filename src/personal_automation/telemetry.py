"""Validate and normalise observations before they reach storage."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from .domain import TelemetrySample, VehicleState


def normalise(sample: TelemetrySample, now: datetime, stale_after: timedelta) -> TelemetrySample:
    """Convert to UTC and remove invalid or stale measurements."""
    if not sample.event_id or sample.observed_at.utcoffset() is None:
        raise ValueError("An event ID and timezone-aware observation are required")
    observed_at = sample.observed_at.astimezone(UTC)
    if observed_at > now:
        raise ValueError("Observation cannot be in the future")
    if now - observed_at >= stale_after or sample.state == VehicleState.UNKNOWN:
        return TelemetrySample(sample.event_id, observed_at, VehicleState.UNKNOWN)
    lat, lon = sample.latitude, sample.longitude
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        lat = lon = None
    battery = sample.battery_percent
    if battery is not None and not 0 <= battery <= 100:
        battery = None
    odometer = sample.odometer_km
    if odometer is not None and not 0 <= odometer < float("inf"):
        odometer = None
    return replace(sample, observed_at=observed_at, latitude=lat, longitude=lon,
                   battery_percent=battery, odometer_km=odometer)
