"""Renew Tesla tokens and retain rotations privately across single-worker restarts."""

import base64
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

TOKEN_URL = "https://fleet-auth.prd.vn.cloud.tesla.com/oauth2/v3/token"
FailureStatus = Literal["action_required", "retrying", "storage_error"]


class TeslaAuthError(Exception):
    """Expose only a fixed authentication category, never HTTP or token details."""

    def __init__(self, status: FailureStatus) -> None:
        """Keep a safe category for status messages and durable warning delivery."""
        super().__init__("Tesla authentication unavailable")
        self.status = status


@dataclass(frozen=True)
class Tokens:
    """Keep both credentials out of debug representations."""

    access: str = field(repr=False)
    refresh: str = field(repr=False)
    expires: datetime | None
    blocked: bool = False


def token_expiry(token: str) -> datetime | None:
    """Read an unverified JWT expiry as a scheduling hint, not proof of validity."""
    try:
        payload = token.split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        expires = data["exp"]
        if type(expires) not in (int, float):
            return None
        return datetime.fromtimestamp(expires, UTC)
    except (ValueError, KeyError, IndexError, TypeError, OSError, OverflowError):
        return None


class TeslaTokenManager:
    """Own one vehicle's credentials; only the single polling worker may renew them."""

    def __init__(self, path: Path, vin: str, client_id: str, access: str,
                 refresh: str = "", expires: datetime | None = None) -> None:
        """Capture env bootstrap values without network calls or credential writes."""
        self.path = path
        self.client_id = client_id
        self.seed = Tokens(access, refresh, expires or token_expiry(access))
        # A changed bootstrap intentionally replaces saved credentials. An unchanged
        # bootstrap must not overwrite refresh tokens rotated by the previous worker.
        bootstrap = json.dumps([vin, client_id, access, refresh, str(expires)])
        self.bootstrap = hashlib.sha256(bootstrap.encode()).hexdigest()
        self.tokens: Tokens | None = None
        self.dirty = False
        self.retry_at: datetime | None = None

    def _load(self) -> None:
        """Prefer saved rotations, reject damaged storage and accept deliberate reseeding."""
        try:
            if self.path.is_symlink():
                raise ValueError
            if not self.path.exists():
                self.tokens = self.seed
                self.dirty = bool(self.seed.refresh)
                return
            data = json.loads(self.path.read_text())
            if not isinstance(data, dict) or data.get("version") != 1:
                raise ValueError
            if data["bootstrap"] != self.bootstrap:
                self.tokens = self.seed
                self.dirty = True
                return
            access, refresh = data["access"], data["refresh"]
            if (not isinstance(access, str) or not re.fullmatch(r"[A-Za-z0-9._~+/=-]+", access)
                    or not isinstance(refresh, str)
                    or (refresh and not re.fullmatch(r"[A-Za-z0-9._~+/=-]+", refresh))):
                raise ValueError
            expires = datetime.fromisoformat(data["expires"]) if data["expires"] else None
            if expires is not None and expires.utcoffset() is None:
                raise ValueError
            if type(data["blocked"]) is not bool:
                raise ValueError
            self.tokens = Tokens(access, refresh, expires, data["blocked"])
        except (OSError, ValueError, KeyError, TypeError):
            raise TeslaAuthError("storage_error") from None

    def _save(self) -> None:
        """Persist both tokens together with owner-only permissions before using them."""
        assert self.tokens is not None
        draft_path = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.is_symlink():
                raise OSError
            data = {"version": 1, "bootstrap": self.bootstrap,
                    "access": self.tokens.access, "refresh": self.tokens.refresh,
                    "expires": self.tokens.expires.isoformat() if self.tokens.expires else None,
                    "blocked": self.tokens.blocked}
            with NamedTemporaryFile(mode="w", dir=self.path.parent, delete=False) as draft:
                draft_path = Path(draft.name)
                json.dump(data, draft)
                draft.flush()
                os.fsync(draft.fileno())
            draft_path.replace(self.path)
            self.dirty = False
        except OSError:
            raise TeslaAuthError("storage_error") from None
        finally:
            if draft_path is not None and draft_path.exists():
                draft_path.unlink()

    def reject(self) -> None:
        """Remember a permanent rejection so restarts do not repeatedly try the same login."""
        assert self.tokens is not None
        self.tokens = Tokens(self.tokens.access, self.tokens.refresh, self.tokens.expires, True)
        self.dirty = bool(self.tokens.refresh)
        if self.dirty:
            self._save()
        raise TeslaAuthError("action_required")

    def get_token(self, now: datetime, *, force: bool = False) -> str:
        """Return usable access or renew once, with a bounded retry rate on temporary errors."""
        if self.tokens is None:
            self._load()
        assert self.tokens is not None
        if self.dirty:
            self._save()
        if self.tokens.blocked:
            raise TeslaAuthError("action_required")
        due = self.tokens.expires is not None and self.tokens.expires <= now + timedelta(seconds=60)
        if not force and not due:
            return self.tokens.access
        if not self.tokens.refresh:
            if force or (self.tokens.expires is not None and self.tokens.expires <= now):
                self.reject()
            return self.tokens.access
        if self.retry_at is not None and now < self.retry_at:
            raise TeslaAuthError("retrying")
        self.retry_at = now + timedelta(seconds=60)
        data = urlencode({"grant_type": "refresh_token", "client_id": self.client_id,
                          "refresh_token": self.tokens.refresh}).encode()
        request = Request(TOKEN_URL, data=data,
                          headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urlopen(request, timeout=10) as response:
                body = json.load(response)
        except HTTPError as error:
            code = error.code
            retry_after = error.headers.get("Retry-After", "") if error.headers else ""
            error.close()
            if code in (400, 401, 403):
                self.reject()
            if retry_after.isdigit() and len(retry_after) <= 8:
                self.retry_at = now + timedelta(seconds=max(60, min(int(retry_after), 86400)))
            raise TeslaAuthError("retrying") from None
        except (OSError, ValueError):
            raise TeslaAuthError("retrying") from None
        try:
            access, refresh, seconds = body["access_token"], body["refresh_token"], body["expires_in"]
            if (not isinstance(access, str) or not re.fullmatch(r"[A-Za-z0-9._~+/=-]+", access)
                    or not isinstance(refresh, str) or not re.fullmatch(r"[A-Za-z0-9._~+/=-]+", refresh)
                    or type(seconds) is not int or seconds <= 60):
                raise ValueError
            expires = now + timedelta(seconds=seconds)
        except (ValueError, KeyError, TypeError, OverflowError):
            raise TeslaAuthError("retrying") from None
        self.tokens = Tokens(access, refresh, expires)
        self.dirty = True
        self._save()
        self.retry_at = None
        return access
