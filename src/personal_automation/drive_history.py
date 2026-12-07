"""Pure calculations shared by the history and Telegram layers."""

from datetime import datetime
from zoneinfo import ZoneInfo

from .domain import TelemetrySample, VehicleState


def detect_transition(previous: str | None, current: VehicleState) -> bool:
    """Return whether a known state changed to a different known state."""
    return previous is not None and current != VehicleState.UNKNOWN and previous != current


def snapshot(sample: TelemetrySample) -> dict[str, float | None]:
    """Select the measurements allowed in a recorded endpoint."""
    return {"latitude": sample.latitude, "longitude": sample.longitude,
            "odometer_km": sample.odometer_km, "battery_percent": sample.battery_percent}


def distance_km(start: float | None, end: float | None) -> float | None:
    """Calculate odometer distance while preserving zero and missing values."""
    if start is None or end is None or end < start:
        return None
    return end - start


def london_time(value: str | None) -> str:
    """Format a stored UTC timestamp in London time."""
    if value is None:
        return "Unavailable"
    return datetime.fromisoformat(value).astimezone(ZoneInfo("Europe/London")).strftime(
        "%d %b %Y %H:%M:%S %Z"
    )
