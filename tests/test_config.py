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
