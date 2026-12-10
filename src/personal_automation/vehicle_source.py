"""Read vehicle observations through a replaceable source boundary."""

import json
import math
from datetime import UTC, datetime
from typing import Protocol
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .domain import TelemetrySample, VehicleState
from .tesla_auth import TeslaAuthError, TeslaTokenManager


class VehicleSource(Protocol):
    """Provide a timestamped observation or report that data is unavailable."""

    def read(self) -> TelemetrySample | None:
        """Return a single observation when one is available."""


class TeslaPollingSource:
    """Read the European Fleet API without sending vehicle commands."""

    def __init__(self, vin: str, token: str, auth: TeslaTokenManager | None = None) -> None:
        """Keep the vehicle and access token private to this adapter."""
        self.url = f"https://fleet-api.prd.eu.vn.cloud.tesla.com/api/1/vehicles/{vin}/vehicle_data?endpoints=drive_state"
        self.token = token
        self.auth = auth
        self.authentication_ok = False

    def read(self) -> TelemetrySample | None:
        """Fetch with valid credentials and retry a rejected token at most once."""
        self.authentication_ok = False
        for attempt in range(2):
            token = self.auth.get_token(datetime.now(UTC), force=attempt == 1) if self.auth else self.token
            try:
                return self._read(token)
            except HTTPError as error:
                code = error.code
                error.close()
                if code != 401:
                    return None
                if attempt == 1 or self.auth is None:
                    if self.auth is not None:
                        self.auth.reject()
                    raise TeslaAuthError("action_required") from None
            except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
                return None
        return None

    def _read(self, token: str) -> TelemetrySample | None:
        """Interpret one authorised vehicle response without storing locations."""
        request = Request(self.url, headers={"Authorization": f"Bearer {token}"})
        with urlopen(request, timeout=10) as response:
            self.authentication_ok = True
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
