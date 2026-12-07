"""Test Telegram commands and HTTP handling with synthetic data."""

from io import BytesIO
from urllib.error import HTTPError, URLError

import pytest
from test_monitoring import NOW, FakeTelegram

from personal_automation import telegram
from personal_automation.app import handle_update
from personal_automation.config import Settings
from personal_automation.database import SQLiteStore


@pytest.mark.parametrize(
    ("command", "expected_key", "expected_value"),
    [
        ("/mode loan", "mode", "LOAN_MONITORING"),
        ("/mode normal", "mode", "NORMAL"),
        ("/recording on", "recording", 1),
        ("/recording off", "recording", 0),
        ("/mock driving", "latest", "DRIVING"),
        ("/status", None, "Mode: NORMAL"),
        ("/help", None, "/mock"),
    ],
)
@pytest.mark.parametrize(("user", "chat"), [(11, 22), (99, 22), (11, 99)])
def test_command_authorisation(tmp_path, command, expected_key, expected_value, user, chat):
    """Require both IDs before processing a command or sending a reply."""
    path = tmp_path / "history.db"
    store = SQLiteStore(path)
    settings = Settings("123:synthetic", 11, 22, path, 120, 90, 30, False)
    client = FakeTelegram()
    if command == "/mode normal":
        handle_update(
            {"update_id": 1, "message": {"from": {"id": 11}, "chat": {"id": 22},
                                          "text": "/mode loan"}},
            store, client, settings, NOW,
        )
    if command == "/recording off":
        store.set_preferences(NOW, recording=True)
    client.calls.clear()
    before = store.status()
    update = {"update_id": 2, "message": {"from": {"id": user}, "chat": {"id": chat},
                                          "text": command}}
    handle_update(update, store, client, settings, NOW)
    if (user, chat) != (11, 22):
        assert store.status() == before
        assert client.calls == []
    else:
        (method, payload), = client.calls
        assert method == "sendMessage"
        assert payload["chat_id"] == 22
        if expected_key is None:
            assert expected_value in payload["text"]
        else:
            assert store.status()[expected_key] == expected_value


def test_offset_survives_reopen(tmp_path):
    """Read the committed polling cursor through a new store instance."""
    path = tmp_path / "history.db"
    SQLiteStore(path).set_offset(42)
    assert SQLiteStore(path).status()["telegram_offset"] == 42


@pytest.mark.parametrize(
    ("response", "retry_after"),
    [
        (b'{"ok": true, "result": {"message_id": 5}}', None),
        (b'{"ok": false}', 0),
        (b'[]', 0),
        (b'invalid JSON', 0),
        (URLError("private request details"), 0),
        (HTTPError("https://example.invalid", 429, "Too Many Requests", {},
                   BytesIO(b'{"parameters": {"retry_after": 70}}')), 70),
    ],
)
def test_telegram_http_response(monkeypatch, response, retry_after):
    """Exercise the real client's parsing and safe exception handling offline."""
    def fake_urlopen(request, timeout):
        """Return a synthetic body or simulate a network error."""
        assert request.full_url.endswith("/sendMessage")
        assert timeout == 15
        if isinstance(response, Exception):
            raise response
        return BytesIO(response)

    monkeypatch.setattr(telegram, "urlopen", fake_urlopen)
    client = telegram.TelegramClient("123:synthetic")
    if retry_after is None:
        assert client.call("sendMessage") == {"message_id": 5}
    else:
        with pytest.raises(telegram.TelegramError, match="^Telegram request failed$") as error:
            client.call("sendMessage")
        assert error.value.retry_after == retry_after
