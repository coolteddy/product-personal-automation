"""Construct synthetic telemetry without Tesla credentials."""

from datetime import datetime, timedelta

from .domain import TelemetrySample, VehicleState


def mock_sample(event_id: str, observed_at: datetime, state: VehicleState) -> TelemetrySample:
    """Build a state-only observation for a manual mock command."""
    return TelemetrySample(event_id, observed_at, state)


def short_journey(start: datetime) -> tuple[TelemetrySample, ...]:
    """Build a three-second journey with no measured odometer increase."""
    return (
        TelemetrySample("demo-parked", start, VehicleState.PARKED),
        TelemetrySample("demo-start", start + timedelta(seconds=1), VehicleState.DRIVING,
                        odometer_km=100, battery_percent=75),
        TelemetrySample("demo-end", start + timedelta(seconds=4), VehicleState.PARKED, odometer_km=100),
    )
