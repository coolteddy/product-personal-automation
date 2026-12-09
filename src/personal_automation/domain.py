from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class VehicleState(StrEnum):
    """The states our mock vehicle can report."""

    PARKED = "PARKED"
    DRIVING = "DRIVING"
    UNKNOWN = "UNKNOWN"


class OperationalMode(StrEnum):
    """The operating modes the user can select."""

    NORMAL = "NORMAL"
    LOAN_MONITORING = "LOAN_MONITORING"


class NotificationPolicy(StrEnum):
    """Describe which drive notifications are enabled."""

    NONE = "NONE"
    START_AND_END_WITH_ACK = "START_AND_END_WITH_ACK"


@dataclass(frozen=True)
class TelemetrySample:
    """Carry a mock observation and optional measurements."""

    event_id: str
    observed_at: datetime
    state: VehicleState
    latitude: float | None = None
    longitude: float | None = None
    odometer_km: float | None = None
    battery_percent: float | None = None
    in_gear_without_motion: bool = False
