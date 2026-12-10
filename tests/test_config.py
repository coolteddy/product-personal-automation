"""Check local Tesla configuration without reading a private .env file."""

import pytest

from personal_automation.config import Settings


@pytest.mark.parametrize(("token", "vin", "valid"), [
    ("", "", True),
    ("synthetic", "1HGBH41JXMN109186", True),
    ("synthetic", "", False),
    ("", "1HGBH41JXMN109186", False),
    ("synthetic", "INVALID", False),
])
def test_tesla_configuration(monkeypatch, token, vin, valid):
    """Require a token and VIN together and keep mock data separate."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:synthetic")
    monkeypatch.setenv("TELEGRAM_AUTHORIZED_USER_ID", "11")
    monkeypatch.setenv("TELEGRAM_AUTHORIZED_CHAT_ID", "22")
    monkeypatch.setenv("TESLA_ACCESS_TOKEN", token)
    monkeypatch.setenv("TESLA_VIN", vin)
    monkeypatch.setenv("DATABASE_PATH", "/data/automation.sqlite3")
    if not valid:
        with pytest.raises(ValueError, match="TESLA_ACCESS_TOKEN"):
            Settings.from_env()
        return
    settings = Settings.from_env()
    assert str(settings.database) == ("/data/tesla.sqlite3" if vin else "/data/automation.sqlite3")


@pytest.mark.parametrize("client,refresh,expiry,valid", [
    ("client", "refresh", "2026-07-01T10:00:00+00:00", True),
    ("client", "", "2026-07-01T10:00:00+00:00", False),
    ("", "refresh", "2026-07-01T10:00:00+00:00", False),
    ("client", "refresh", "2026-07-01T10:00:00", False),
    ("client", "refresh", "invalid", False),
    ("client", "bad\nvalue", "2026-07-01T10:00:00+00:00", False),
])
def test_refresh_configuration(monkeypatch, client, refresh, expiry, valid):
    """Require complete renewable credentials with an aware expiry and private repr."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:synthetic")
    monkeypatch.setenv("TELEGRAM_AUTHORIZED_USER_ID", "11")
    monkeypatch.setenv("TELEGRAM_AUTHORIZED_CHAT_ID", "22")
    monkeypatch.setenv("TESLA_ACCESS_TOKEN", "synthetic-access")
    monkeypatch.setenv("TESLA_VIN", "1HGBH41JXMN109186")
    monkeypatch.setenv("TESLA_CLIENT_ID", client)
    monkeypatch.setenv("TESLA_REFRESH_TOKEN", refresh)
    monkeypatch.setenv("TESLA_TOKEN_EXPIRES_AT", expiry)
    if not valid:
        with pytest.raises(ValueError, match="TESLA_CLIENT_ID"):
            Settings.from_env()
        return
    settings = Settings.from_env()
    assert settings.tesla_refresh_token == refresh
    assert settings.tesla_expires_at.utcoffset() is not None
    assert "synthetic-access" not in repr(settings)
    assert "tesla_refresh_token" not in repr(settings)
