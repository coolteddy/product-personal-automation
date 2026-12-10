"""Read runtime configuration without exposing credentials."""

import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    """Hold one bot's private configuration and history settings."""

    token: str = field(repr=False)
    user_id: int = field(repr=False)
    chat_id: int = field(repr=False)
    database: Path
    stale_seconds: int
    summary_days: int
    route_days: int
    route_points: bool
    tesla_token: str = field(default="", repr=False)
    tesla_vin: str = field(default="", repr=False)
    tesla_client_id: str = field(default="", repr=False)
    tesla_refresh_token: str = field(default="", repr=False)
    tesla_expires_at: datetime | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        """Read and validate environment values without echoing their contents."""
        token = os.getenv("TELEGRAM_BOT_TOKEN", "")
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
            raise ValueError("Set a valid TELEGRAM_BOT_TOKEN")
        user_id = integer_setting("TELEGRAM_AUTHORIZED_USER_ID")
        chat_id = integer_setting("TELEGRAM_AUTHORIZED_CHAT_ID")
        stale = integer_setting("TELEMETRY_STALE_SECONDS", "120")
        summary = integer_setting("DRIVE_RETENTION_DAYS", "90")
        route = integer_setting("ROUTE_RETENTION_DAYS", "30")
        points = os.getenv("RECORD_ROUTE_POINTS", "off").lower()
        if user_id <= 0 or chat_id == 0 or min(stale, summary, route) <= 0:
            raise ValueError("Check Telegram IDs and positive telemetry/retention settings")
        if route > summary or points not in {"on", "off"}:
            raise ValueError("Check route retention and RECORD_ROUTE_POINTS")
        tesla_token = os.getenv("TESLA_ACCESS_TOKEN", "").strip()
        vin = os.getenv("TESLA_VIN", "").strip().upper()
        if bool(tesla_token) != bool(vin) or (vin and not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", vin)):
            raise ValueError("Set TESLA_ACCESS_TOKEN and a valid TESLA_VIN together")
        default_db = "data/tesla.sqlite3" if vin else "data/automation.sqlite3"
        path = Path(os.getenv("DATABASE_PATH", default_db))
        if vin and path.name == "automation.sqlite3":
            path = path.with_name("tesla.sqlite3")
        client_id = os.getenv("TESLA_CLIENT_ID", "").strip()
        refresh = os.getenv("TESLA_REFRESH_TOKEN", "").strip()
        expiry_text = os.getenv("TESLA_TOKEN_EXPIRES_AT", "").strip()
        expires = None
        if client_id or refresh or expiry_text:
            try:
                expires = datetime.fromisoformat(expiry_text)
                if (not tesla_token or not re.fullmatch(r"[A-Za-z0-9_-]+", client_id)
                        or not re.fullmatch(r"[A-Za-z0-9._~+/=-]+", refresh)
                        or expires.utcoffset() is None):
                    raise ValueError
            except ValueError:
                raise ValueError("Set TESLA_CLIENT_ID, TESLA_REFRESH_TOKEN and an aware "
                                 "TESLA_TOKEN_EXPIRES_AT together with Tesla access settings") from None
        return cls(token, user_id, chat_id, path, stale, summary, route, points == "on", tesla_token, vin,
                   client_id, refresh, expires)


def integer_setting(name: str, default: str = "") -> int:
    """Convert one setting to an integer and name it safely on failure."""
    try:
        return int(os.getenv(name, default))
    except ValueError:
        raise ValueError(f"{name} must be an integer") from None
