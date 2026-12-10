"""Check the standalone authorisation helper with synthetic credentials only."""

import importlib.util
import io
import json
import stat
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "tesla-authorize.py"
spec = importlib.util.spec_from_file_location("tesla_authorize", SCRIPT)
assert spec is not None and spec.loader is not None
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)
NOW = datetime(2026, 1, 1, tzinfo=UTC)
VIN = "1HGBH41JXMN109186"


def token_response():
    """Return invented credentials suitable for public CI."""
    return {"access_token": "synthetic-access", "refresh_token": "synthetic-refresh", "expires_in": 3600}


def test_credentials_and_private_env(tmp_path):
    """Preserve unrelated settings, replace old credentials and restrict permissions."""
    path = tmp_path / ".env"
    path.write_text("# Local settings\nTELEGRAM_BOT_TOKEN=synthetic\nTESLA_ACCESS_TOKEN=old\n")
    values = helper.credential_values("synthetic-client", VIN, token_response(), NOW)
    helper.save_env(path, values)
    contents = path.read_text()
    assert "TELEGRAM_BOT_TOKEN=synthetic\n" in contents
    assert "TESLA_ACCESS_TOKEN=old" not in contents
    assert contents.count("TESLA_ACCESS_TOKEN=") == 1
    assert "TESLA_REFRESH_TOKEN=synthetic-refresh\n" in contents
    assert "TESLA_TOKEN_EXPIRES_AT=2026-01-01T01:00:00+00:00\n" in contents
    assert "TESLA_CLIENT_SECRET" not in contents
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.parametrize("field,value", [
    ("refresh_token", None), ("access_token", "bad\nINJECTED=value"),
    ("expires_in", True), ("expires_in", 0), ("expires_in", "3600"),
    ("expires_in", 10**100),
])
def test_bad_token_response(field, value):
    """Reject missing tokens, env injection and unusable expiry values."""
    response = token_response()
    response[field] = value
    with pytest.raises(helper.AuthorizationError):
        helper.credential_values("synthetic-client", VIN, response, NOW)


@pytest.mark.parametrize("callback", [
    "https://example.invalid/callback?state=expected&code=synthetic",
    "http://localhost:8765/callback?state=wrong&code=synthetic",
    "http://localhost:8765/callback?state=expected&code=one&code=two",
    "http://localhost:8765/callback?state=expected&error=access_denied",
])
def test_callback_rejected(callback):
    """Reject a different redirect, mismatched state and invalid code counts."""
    with pytest.raises(helper.AuthorizationError):
        helper.callback_code(callback, "expected")


def test_callback_accepted():
    """Accept exactly one code belonging to this authorisation attempt."""
    assert helper.callback_code(
        "http://localhost:8765/callback?state=expected&code=synthetic", "expected"
    ) == "synthetic"
    assert "offline_access" in helper.SCOPES.split()


def test_exchange_without_network(monkeypatch):
    """Send the correct token request without using the vehicle API."""
    def open_response(request, timeout):
        """Inspect the synthetic request and supply a fake response."""
        assert request.full_url == helper.TOKEN_URL
        assert timeout == 15
        form = parse_qs(request.data.decode())
        assert form["grant_type"] == ["authorization_code"]
        assert form["client_secret"] == ["synthetic-secret"]
        assert form["audience"] == [helper.AUDIENCE]
        return io.StringIO(json.dumps(token_response()))

    monkeypatch.setattr(helper, "urlopen", open_response)
    assert helper.exchange_code("synthetic-client", "synthetic-secret", "code") == token_response()


def test_http_error_is_private(monkeypatch):
    """Keep private HTTP bodies out of exceptions and output."""
    def fail(request, timeout):
        """Simulate a response body containing a secret."""
        raise HTTPError(helper.TOKEN_URL, 401, "synthetic-secret", {}, None)

    monkeypatch.setattr(helper, "urlopen", fail)
    with pytest.raises(helper.AuthorizationError) as error:
        helper.exchange_code("synthetic-client", "synthetic-secret", "code")
    assert "synthetic-secret" not in str(error.value)


def test_symlink_rejected(tmp_path):
    """Avoid overwriting a credential file reached through a symlink."""
    target = tmp_path / "target"
    target.write_text("unchanged")
    path = tmp_path / ".env"
    path.symlink_to(target)
    with pytest.raises(helper.AuthorizationError):
        helper.save_env(path, {})
    assert target.read_text() == "unchanged"


def test_failed_replace_preserves_env(tmp_path, monkeypatch):
    """Leave the original file intact and remove the private temporary file."""
    path = tmp_path / ".env"
    path.write_text("unchanged")

    def fail_replace(self, target):
        """Simulate a failed filesystem rename."""
        raise OSError("synthetic filesystem failure")

    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(helper.AuthorizationError):
        helper.save_env(path, {"TESLA_ACCESS_TOKEN": "synthetic"})
    assert path.read_text() == "unchanged"
    assert list(tmp_path.iterdir()) == [path]
