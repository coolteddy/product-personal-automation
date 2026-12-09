"""Read vehicle observations through a replaceable source boundary."""

import json
import math
from datetime import UTC, datetime
from typing import Protocol
from urllib.request import Request, urlopen

from .domain import TelemetrySample, VehicleState


class VehicleSource(Protocol):
    """Provide a timestamped observation or report that data is unavailable."""

    def read(self) -> TelemetrySample | None:
        """Return a single observation when one is available."""


class TeslaPollingSource:
    """Read the European Fleet API without sending vehicle commands."""

    def __init__(self, vin: str, token: str) -> None:
        """Keep the vehicle and access token private to this adapter."""
        self.url = f"https://fleet-api.prd.eu.vn.cloud.tesla.com/api/1/vehicles/{vin}/vehicle_data?endpoints=drive_state"
        self.token = token

    def read(self) -> TelemetrySample | None:
        """Fetch one live response and interpret its drive state."""
        request = Request(self.url, headers={"Authorization": f"Bearer {self.token}"})
        try:
            with urlopen(request, timeout=10) as response:
                data = json.load(response)["response"]["drive_state"]
            timestamp = data["timestamp"]
            if type(timestamp) not in (int, float) or not math.isfinite(timestamp):
                return None
            observed_at = datetime.fromtimestamp(timestamp / 1000, UTC)
            speed = data.get("speed")
            gear = data.get("shift_state")
            moving = type(speed) in (int, float) and math.isfinite(speed) and speed != 0
            in_gear_without_motion = not moving and gear in ("D", "R")
            if moving:
                state = VehicleState.DRIVING
            elif gear == "P":
                state = VehicleState.PARKED
            elif in_gear_without_motion:
                state = VehicleState.DRIVING
            elif type(speed) in (int, float) and math.isfinite(speed):
                state = VehicleState.UNKNOWN
            else:
                return None
            return TelemetrySample(f"tesla:{timestamp}", observed_at, state,
                                   in_gear_without_motion=in_gear_without_motion)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
            return None
