"""Verify renewable authentication and warning delivery with synthetic credentials."""

import base64
import json
import stat
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs

import pytest
from test_monitoring import FakeTelegram

from personal_automation import app, tesla_auth, vehicle_source
from personal_automation.alerting import dispatch_authentication
from personal_automation.app import handle_update
from personal_automation.config import Settings
from personal_automation.database import SQLiteStore
from personal_automation.domain import TelemetrySample, VehicleState
from personal_automation.polling import poll_once
from personal_automation.tesla_auth import (
    TeslaAuthError,
    TeslaTokenManager,
    Tokens,
    token_expiry,
)

NOW = datetime(2026, 7, 1, 10, tzinfo=UTC)


def manager(path, access="original-access", refresh="original-refresh"):
    """Build a manager from unchanged synthetic env bootstrap values."""
    return TeslaTokenManager(path, "synthetic-vin", "synthetic-client", access, refresh,
                             NOW + timedelta(seconds=30))


def grant():
    """Return a synthetic refresh response with a one-hour lifetime."""
    return {"access_token": "rotated-access", "refresh_token": "rotated-refresh", "expires_in": 3600}


def install_refresh(monkeypatch, response=None):
    """Capture refresh forms and substitute responses without contacting Tesla."""
    calls = []

    def fake_open(request, timeout):
        """Return a synthetic grant or simulate a safe HTTP/network failure."""
        assert request.full_url == tesla_auth.TOKEN_URL
        assert timeout == 10
        calls.append(parse_qs(request.data.decode()))
        if isinstance(response, Exception):
            raise response
        return BytesIO(json.dumps(grant() if response is None else response).encode())

    monkeypatch.setattr(tesla_auth, "urlopen", fake_open)
    return calls


def test_rotation_restart_and_next_exchange(tmp_path, monkeypatch):
    """Reuse saved rotation after restart and submit the replacement refresh token next."""
    calls = install_refresh(monkeypatch)
    path = tmp_path / "tesla-tokens.json"
    auth = manager(path)
    assert auth.get_token(NOW) == "rotated-access"
    assert calls[0]["refresh_token"] == ["original-refresh"]
    assert calls[0]["client_id"] == ["synthetic-client"]
    assert calls[0]["grant_type"] == ["refresh_token"]
    assert "client_secret" not in calls[0]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    restarted = manager(path)
    assert restarted.get_token(NOW + timedelta(minutes=5)) == "rotated-access"
    assert len(calls) == 1
    restarted.get_token(NOW + timedelta(seconds=3540))
    assert calls[-1]["refresh_token"] == ["rotated-refresh"]
    assert "rotated-access" not in repr(restarted.tokens)
    assert "rotated-refresh" not in repr(restarted.tokens)


def test_changed_env_reseeds_intentionally(tmp_path, monkeypatch):
    """A deliberate new authorisation replaces saved rotations and rejected status."""
    install_refresh(monkeypatch)
    path = tmp_path / "tesla-tokens.json"
    auth = manager(path)
    auth.get_token(NOW)
    with pytest.raises(TeslaAuthError):
        auth.reject()
    new = manager(path, access="new-access", refresh="new-refresh")
    assert new.get_token(NOW - timedelta(minutes=5)) == "new-access"
    assert not new.tokens.blocked


@pytest.mark.parametrize("code", [400, 401, 403])
def test_rejected_refresh_does_not_repeat_after_restart(tmp_path, monkeypatch, code):
    """Persist a rejected grant and require new authorisation rather than retry forever."""
    failure = HTTPError(tesla_auth.TOKEN_URL, code, "private-body", {}, BytesIO(b"private-body"))
    calls = install_refresh(monkeypatch, failure)
    path = tmp_path / "tesla-tokens.json"
    for auth in (manager(path), manager(path)):
        with pytest.raises(TeslaAuthError) as error:
            auth.get_token(NOW)
        assert error.value.status == "action_required"
        assert "private-body" not in str(error.value)
    assert len(calls) == 1


@pytest.mark.parametrize("response", [URLError("private-url"), {}, [],
    {"access_token": "rotated", "refresh_token": "bad\nheader", "expires_in": 3600},
    {"access_token": "rotated", "refresh_token": "refresh", "expires_in": True},
    {"access_token": "rotated", "refresh_token": "refresh", "expires_in": 10**100},
])
def test_temporary_refresh_errors_are_rate_limited(tmp_path, monkeypatch, response):
    """Keep old tokens on unusable responses and retry no more than once per minute."""
    calls = install_refresh(monkeypatch, response)
    auth = manager(tmp_path / "tesla-tokens.json")
    for seconds in (0, 1, 59, 60):
        with pytest.raises(TeslaAuthError) as error:
            auth.get_token(NOW + timedelta(seconds=seconds))
        assert error.value.status == "retrying"
    assert len(calls) == 2
    assert auth.tokens.access == "original-access"


def test_retry_after_is_respected(tmp_path, monkeypatch):
    """Wait for Tesla's numeric rate-limit delay rather than retry at minute one."""
    failure = HTTPError(tesla_auth.TOKEN_URL, 429, "private", {"Retry-After": "180"}, None)
    calls = install_refresh(monkeypatch, failure)
    auth = manager(tmp_path / "tesla-tokens.json")
    for seconds in (0, 60, 179):
        with pytest.raises(TeslaAuthError):
            auth.get_token(NOW + timedelta(seconds=seconds))
    assert len(calls) == 1


def test_failed_rotation_write_retries_disk_not_refresh(tmp_path, monkeypatch):
    """Retain new tokens in memory and persist them before any further refresh."""
    calls = install_refresh(monkeypatch)
    auth = manager(tmp_path / "tesla-tokens.json")
    auth.get_token(NOW - timedelta(minutes=5))
    replace_file = Path.replace

    def fail(self, target):
        """Simulate disk failure after Tesla rotates the credentials."""
        raise OSError("private filesystem error")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(TeslaAuthError) as error:
        auth.get_token(NOW)
    assert error.value.status == "storage_error"
    assert auth.tokens.refresh == "rotated-refresh"
    assert len(list(tmp_path.iterdir())) == 1
    monkeypatch.setattr(Path, "replace", replace_file)
    assert auth.get_token(NOW + timedelta(seconds=60)) == "rotated-access"
    assert len(calls) == 1
    assert manager(auth.path).get_token(NOW + timedelta(seconds=61)) == "rotated-access"


@pytest.mark.parametrize("kind", ["corrupt", "symlink"])
def test_damaged_storage_is_not_silently_overwritten(tmp_path, monkeypatch, kind):
    """Report a storage problem rather than overwriting a potentially newer refresh token."""
    calls = install_refresh(monkeypatch)
    path = tmp_path / "tesla-tokens.json"
    if kind == "corrupt":
        path.write_text("invalid JSON")
    else:
        target = tmp_path / "target"
        target.write_text("invalid JSON")
        path.symlink_to(target)
    with pytest.raises(TeslaAuthError) as error:
        manager(path).get_token(NOW)
    assert error.value.status == "storage_error"
    assert path.read_text() == "invalid JSON"
    assert not calls


def test_legacy_expired_access_fails_without_network(tmp_path, monkeypatch):
    """Recognise an expired static JWT while retaining access-token-only compatibility."""
    calls = install_refresh(monkeypatch)
    payload = base64.urlsafe_b64encode(json.dumps({"exp": NOW.timestamp() - 1}).encode()).decode()
    token = "header." + payload.rstrip("=") + ".signature"
    assert token_expiry(token) == NOW - timedelta(seconds=1)
    auth = TeslaTokenManager(tmp_path / "tokens.json", "vin", "", token)
    with pytest.raises(TeslaAuthError) as error:
        auth.get_token(NOW)
    assert error.value.status == "action_required"
    assert token_expiry("synthetic") is None
    assert not calls


def test_one_vehicle_401_triggers_one_refresh(tmp_path, monkeypatch):
    """Refresh on an unexpected 401 and retry the vehicle once with the new token."""
    refresh_calls = install_refresh(monkeypatch)
    auth = TeslaTokenManager(tmp_path / "tokens.json", "vin", "client", "original", "refresh",
                             datetime(2099, 1, 1, tzinfo=UTC))
    headers = []

    def vehicle_read(request, timeout):
        """Reject old access then accept the rotated token without real requests."""
        headers.append(request.get_header("Authorization"))
        if len(headers) == 1:
            raise HTTPError(request.full_url, 401, "private", {}, None)
        return BytesIO(json.dumps({"response": {"drive_state": {
            "timestamp": int(NOW.timestamp() * 1000), "speed": 10, "shift_state": "D",
        }}}).encode())

    monkeypatch.setattr(vehicle_source, "urlopen", vehicle_read)
    source = vehicle_source.TeslaPollingSource("vin", "original", auth)
    assert source.read().state == VehicleState.DRIVING
    assert headers == ["Bearer original", "Bearer rotated-access"]
    assert len(refresh_calls) == 1
    assert source.authentication_ok


def test_second_vehicle_401_blocks_further_requests(tmp_path, monkeypatch):
    """A still-rejected fresh token ends retrying and never fabricates vehicle state."""
    calls = install_refresh(monkeypatch)
    auth = TeslaTokenManager(tmp_path / "tokens.json", "vin", "client", "original", "refresh",
                             datetime(2099, 1, 1, tzinfo=UTC))
    vehicle_calls = []

    def reject_vehicle(request, timeout):
        """Simulate a user token that remains unauthorised after renewal."""
        vehicle_calls.append(request)
        raise HTTPError(request.full_url, 401, "private", {}, None)

    monkeypatch.setattr(vehicle_source, "urlopen", reject_vehicle)
    source = vehicle_source.TeslaPollingSource("vin", "original", auth)
    for _ in range(2):
        with pytest.raises(TeslaAuthError) as error:
            source.read()
        assert error.value.status == "action_required"
    assert len(vehicle_calls) == 2
    assert len(calls) == 1


def test_auth_warning_restart_retry_and_recovery(tmp_path):
    """Send one warning without a vehicle baseline and retry Telegram across restart."""
    path = tmp_path / "history.db"
    store = SQLiteStore(path)
    store.record_authentication("action_required", NOW)
    client = FakeTelegram(retry_after=90)
    dispatch_authentication(store, client, 22, lambda: NOW)
    store = SQLiteStore(path)
    store.record_authentication("action_required", NOW + timedelta(seconds=1))
    client.retry_after = 0
    dispatch_authentication(store, client, 22, lambda: NOW + timedelta(seconds=89))
    assert len(client.calls) == 1
    dispatch_authentication(store, client, 22, lambda: NOW + timedelta(seconds=90))
    assert len(client.calls) == 2
    assert "Renew Tesla authorisation" in client.calls[-1][1]["text"]
    assert "reply_markup" not in client.calls[-1][1]
    store.record_authentication("storage_error", NOW + timedelta(seconds=91))
    dispatch_authentication(store, client, 22, lambda: NOW + timedelta(seconds=120))
    assert len(client.calls) == 2
    store.record_authentication("ok", NOW + timedelta(seconds=121))
    store.record_authentication("retrying", NOW + timedelta(seconds=122))
    dispatch_authentication(store, client, 22, lambda: NOW + timedelta(seconds=122))
    assert len(client.calls) == 3


def test_auth_failure_preserves_drive_and_does_not_claim_recovery(tmp_path):
    """Keep a live journey open and unknown until a successful authenticated reading."""
    store = SQLiteStore(tmp_path / "history.db")
    store.process(TelemetrySample("start", NOW, VehicleState.DRIVING), NOW, live=True)

    class BrokenSource:
        """Represent a failed refresh grant."""

        def read(self):
            """Report a credential problem without vehicle data."""
            raise TeslaAuthError("action_required")

    class OfflineSource:
        """Represent a network failure after the authentication failure."""

        def read(self):
            """Return no reading and no authentication success evidence."""
            return

    poll_once(BrokenSource(), store, lambda: NOW)
    poll_once(OfflineSource(), store, lambda: NOW)
    assert store.authentication_status()["status"] == "action_required"
    assert store.status()["latest"] == "UNKNOWN"
    assert store.due_warning(NOW) is None
    with store.transaction() as db:
        assert db.execute("SELECT ended FROM drives").fetchone()[0] is None


def test_worker_off_keeps_auth_warning_delivery(tmp_path, monkeypatch):
    """Do not refresh or read Tesla while off, but deliver an already queued warning."""
    path = tmp_path / "history.db"
    store = SQLiteStore(path)
    store.record_authentication("action_required", NOW)

    class EndingTelegram(FakeTelegram):
        """End one deterministic worker iteration after outbound delivery."""

        def call(self, method, **payload):
            """Record alerts and stop at Telegram update polling."""
            if method == "getUpdates":
                raise KeyboardInterrupt
            return super().call(method, **payload)

    def unexpected_token(self, now, *, force=False):
        """Fail if the stopped worker tries to read or renew access."""
        pytest.fail("Stopped monitoring must not use Tesla credentials")

    client = EndingTelegram()
    monkeypatch.setattr(app, "utc_now", lambda: NOW)
    monkeypatch.setattr(app, "TelegramClient", lambda _: client)
    monkeypatch.setattr(TeslaTokenManager, "get_token", unexpected_token)
    settings = Settings("123:synthetic", 11, 22, path, 120, 90, 30, False, "synthetic", "vin")
    with pytest.raises(KeyboardInterrupt):
        app.run(settings)
    assert len(client.calls) == 1
    assert "Tesla authentication failed" in client.calls[0][1]["text"]
    assert not path.with_name("tesla-tokens.json").exists()
    request = {"update_id": 1, "message": {"from": {"id": 11}, "chat": {"id": 22}, "text": "/status"}}
    handle_update(request, store, client, settings, NOW)
    assert "Tesla authentication: action required" in client.calls[-1][1]["text"]
    assert "Fresh vehicle data: unavailable" in client.calls[-1][1]["text"]
    unauthorised = replace(settings, user_id=99)
    before = len(client.calls)
    handle_update(request, store, client, unauthorised, NOW)
    assert len(client.calls) == before


def test_tokens_repr_is_private():
    """Dataclass representations must not include token values."""
    assert "synthetic-secret" not in repr(Tokens("synthetic-secret", "synthetic-secret", NOW))


def test_authentication_escalation_follows_up_once(tmp_path):
    """Follow a temporary warning with one permanent-login warning across restarts."""
    path = tmp_path / "history.db"
    store = SQLiteStore(path)
    client = FakeTelegram()
    store.record_authentication("retrying", NOW)
    dispatch_authentication(store, client, 22, lambda: NOW)
    assert "retry automatically" in client.calls[-1][1]["text"]
    later = NOW + timedelta(minutes=1)
    store = SQLiteStore(path)
    store.record_authentication("action_required", later)
    client.retry_after = 90
    dispatch_authentication(store, client, 22, lambda: later)
    store = SQLiteStore(path)
    store.record_authentication("action_required", later + timedelta(seconds=1))
    client.retry_after = 0
    dispatch_authentication(store, client, 22, lambda: later + timedelta(seconds=89))
    assert len(client.calls) == 2
    dispatch_authentication(store, client, 22, lambda: later + timedelta(seconds=90))
    assert len(client.calls) == 3
    assert "Renew Tesla authorisation" in client.calls[-1][1]["text"]
    # Intermediate failures cannot keep rearming the action-required follow-up.
    for status in ("action_required", "storage_error", "retrying", "action_required"):
        store = SQLiteStore(path)
        store.record_authentication(status, later + timedelta(minutes=2))
        dispatch_authentication(store, client, 22, lambda: later + timedelta(minutes=2))
    assert len(client.calls) == 3
    store.record_authentication("ok", later + timedelta(minutes=3))
    store.record_authentication("retrying", later + timedelta(minutes=4))
    dispatch_authentication(store, client, 22, lambda: later + timedelta(minutes=4))
    store.record_authentication("action_required", later + timedelta(minutes=5))
    dispatch_authentication(store, client, 22, lambda: later + timedelta(minutes=5))
    assert len(client.calls) == 5


def test_authentication_escalation_upgrades_existing_table(tmp_path):
    """Add the escalation marker to the earlier authentication-table layout safely."""
    import sqlite3

    path = tmp_path / "history.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE authentication (id INTEGER PRIMARY KEY, status TEXT, due TEXT, sent INTEGER)")
        db.execute("INSERT INTO authentication VALUES (1, 'retrying', ?, 1)", (NOW.isoformat(),))
    store = SQLiteStore(path)
    store.record_authentication("action_required", NOW)
    client = FakeTelegram()
    dispatch_authentication(store, client, 22, lambda: NOW)
    assert len(client.calls) == 1
    assert "Renew Tesla authorisation" in client.calls[0][1]["text"]


def test_recovery_cancels_pending_auth_warning_and_closes_drive(tmp_path):
    """Resume the original journey after credential recovery without inventing its end."""
    store = SQLiteStore(tmp_path / "history.db")
    store.process(TelemetrySample("start", NOW, VehicleState.DRIVING), NOW, live=True)
    store.record_authentication("action_required", NOW)

    class RecoveredSource:
        """Return one fresh parked reading after authorisation is restored."""

        def read(self):
            """Supply the genuine observed end instead of closing during the outage."""
            return TelemetrySample("end", NOW + timedelta(minutes=5), VehicleState.PARKED)

    later = NOW + timedelta(minutes=5)
    poll_once(RecoveredSource(), store, lambda: later)
    assert store.authentication_status()["status"] == "ok"
    client = FakeTelegram()
    dispatch_authentication(store, client, 22, lambda: later)
    assert not client.calls
    with store.transaction() as db:
        drive, = db.execute("SELECT started, ended FROM drives").fetchall()
    assert drive["started"] == NOW.isoformat()
    assert drive["ended"] == later.isoformat()


def test_401_without_refresh_is_an_authentication_failure(monkeypatch):
    """Keep compatibility for static access while distinguishing its rejected credential."""
    def reject(request, timeout):
        """Reject a static token without exposing Tesla's body."""
        raise HTTPError(request.full_url, 401, "private", {}, None)

    monkeypatch.setattr(vehicle_source, "urlopen", reject)
    with pytest.raises(TeslaAuthError) as error:
        vehicle_source.TeslaPollingSource("vin", "synthetic").read()
    assert error.value.status == "action_required"
