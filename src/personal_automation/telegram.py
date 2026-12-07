"""Small outbound Telegram client with sanitised errors."""

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class TelegramError(Exception):
    """Represent a transport failure without exposing request data."""

    def __init__(self, retry_after: int = 0) -> None:
        """Carry an optional server-directed retry delay."""
        super().__init__("Telegram request failed")
        self.retry_after = retry_after


class TelegramClient:
    """Send JSON requests to the bot's HTTPS API."""

    def __init__(self, token: str) -> None:
        """Build the private API base URL."""
        self._base = f"https://api.telegram.org/bot{token}/"

    def call(self, method: str, **payload):
        """Execute one request and return its result or a safe error."""
        request = Request(self._base + method, json.dumps(payload).encode(),
                          {"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=15) as response:
                body = json.load(response)
        except HTTPError as error:
            with error:
                try:
                    retry = json.load(error).get("parameters", {}).get("retry_after", 0)
                except (ValueError, AttributeError, OSError):
                    retry = 0
            raise TelegramError(retry if type(retry) is int and retry > 0 else 0) from None
        except (URLError, OSError, ValueError):
            raise TelegramError() from None
        if not isinstance(body, dict) or not body.get("ok"):
            raise TelegramError()
        return body.get("result")
