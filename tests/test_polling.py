"""Exercise the manually enabled polling trial without live credentials."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO

import pytest
from test_monitoring import FakeTelegram

from personal_automation import app, vehicle_source
from personal_automation.alerting import dispatch_once, dispatch_warning
from personal_automation.app import handle_update
from personal_automation.config import Settings
from personal_automation.database import SQLiteStore
from personal_automation.domain import TelemetrySample, VehicleState
from personal_automation.polling import poll_once

NOW = datetime(2026, 7, 1, 10, tzinfo=UTC)


class Source:
    """Return the reading selected by the test."""

    sample: TelemetrySample | None = None

    def read(self) -> TelemetrySample | None:
        """Return the current reading."""
        return self.sample


@pytest.mark.parametrize(("ahead", "accepted"), [(1.8, True), (5, True), (6, False)])
def test_poll_timestamp_ahead(tmp_path, ahead, accepted):
    """Clamp small clock differences and reject readings beyond the tolerance."""
    store = SQLiteStore(tmp_path / "history.db")
    source = Source()
    source.sample = TelemetrySample(
        "moving", NOW + timedelta(seconds=ahead), VehicleState.DRIVING,
    )
    poll_once(source, store, lambda: NOW)
    alerts = store.due(NOW)
    if accepted:
        alert, = alerts
        assert alert["started"] == NOW.isoformat()
    else:
        assert not alerts
        assert store.status()["latest"] == "UNKNOWN"


def test_manual_monitoring(tmp_path):
    """Start after hours, persist overnight and stop on command."""
    path = tmp_path / "history.db"
    settings = Settings("123:synthetic", 11, 22, path, 120, 90, 30, False, "synthetic", "synthetic")
    store = SQLiteStore(path)
    client = FakeTelegram()
    request = {"update_id": 1, "message": {"text": "/monitor on", "from": {"id": 99}, "chat": {"id": 22}}}
    after_hours = NOW.replace(hour=20, minute=6)
    handle_update(request, store, client, settings, after_hours)
    assert not store.monitoring_enabled()
    request["message"]["from"]["id"] = 11
    handle_update(request, store, client, settings, after_hours)
    assert store.monitoring_enabled()
    assert client.calls[-1][1]["text"] == "Tesla polling enabled."
    store = SQLiteStore(path)
    next_day = after_hours + timedelta(hours=5)
    request["update_id"] = 2
    request["message"]["text"] = "/status"
    handle_update(request, store, client, settings, next_day)
    assert "Tesla polling: on" in client.calls[-1][1]["text"]
    request["update_id"] = 3
    request["message"]["text"] = "/monitor off"
    handle_update(request, store, client, settings, next_day)
    assert not SQLiteStore(path).monitoring_enabled()


def test_legacy_monitor_date_does_not_start_polling(tmp_path):
    """An old scheduled session stays off until manually enabled again."""
    store = SQLiteStore(tmp_path / "history.db")
    with store.transaction() as db:
        db.execute("UPDATE monitor SET enabled_day='2026-07-01'")
    assert not store.monitoring_enabled()


def test_parked_outage_and_recovery(tmp_path):
    """A fresh parked poll resets failures and an outage warns only once."""
    path = tmp_path / "history.db"
    store = SQLiteStore(path)
    source = Source()
    parked = TelemetrySample("parked", NOW, VehicleState.PARKED)
    source.sample = parked
    poll_once(source, store, lambda: NOW)
    source.sample = None
    poll_once(source, store, lambda: NOW)
    source.sample = replace(parked, event_id="recovered")
    poll_once(source, store, lambda: NOW)
    assert store.due_warning(NOW) is None
    source.sample = None
    poll_once(source, store, lambda: NOW)
    assert store.due_warning(NOW) is None
    store = SQLiteStore(path)
    poll_once(source, store, lambda: NOW)
    client = FakeTelegram()
    dispatch_warning(store, client, 22, lambda: NOW)
    assert "Check the Tesla app" in client.calls[0][1]["text"]
    assert "reply_markup" not in client.calls[0][1]
    store = SQLiteStore(path)
    poll_once(source, store, lambda: NOW)
    dispatch_warning(store, client, 22, lambda: NOW)
    assert len(client.calls) == 1


def test_live_drive_outage_and_one_summary(tmp_path):
    """Warn and acknowledge during a drive, then send one end summary."""
    path = tmp_path / "history.db"
    store = SQLiteStore(path)
    source = Source()
    stopped_in_gear = TelemetrySample("stopped", NOW, VehicleState.DRIVING,
                                     in_gear_without_motion=True)
    source.sample = stopped_in_gear
    poll_once(source, store, lambda: NOW)
    assert not store.due(NOW)
    source.sample = TelemetrySample("moving", NOW, VehicleState.DRIVING)
    poll_once(source, store, lambda: NOW)
    client = FakeTelegram()
    dispatch_once(store, client, 22, lambda: NOW)
    assert "drive detected" in client.calls[0][1]["text"]
    store = SQLiteStore(path)
    source.sample = replace(stopped_in_gear, event_id="traffic")
    poll_once(source, store, lambda: NOW)
    assert store.status()["latest"] == "DRIVING"
    assert not store.due(NOW)
    later = NOW + timedelta(minutes=3)
    poll_once(source, store, lambda: later)
    source.sample = None
    poll_once(source, store, lambda: later)
    dispatch_warning(store, client, 22, lambda: later)
    payload = client.calls[-1][1]
    assert "Lost contact" in payload["text"]
    callback = payload["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
    assert store.acknowledge_warning(callback.removeprefix("outage:v1:")) == "ACKNOWLEDGED"
    source.sample = TelemetrySample("moving-again", later, VehicleState.DRIVING)
    poll_once(source, store, lambda: later)
    source.sample = TelemetrySample("parked", later, VehicleState.PARKED)
    poll_once(source, store, lambda: later)
    dispatch_once(store, client, 22, lambda: later)
    assert "drive ended" in client.calls[-1][1]["text"]
    assert "reply_markup" not in client.calls[-1][1]
    assert not store.due(later + timedelta(minutes=2))


@pytest.mark.parametrize(("speed", "gear", "state", "in_gear"), [
    (12, "D", VehicleState.DRIVING, False),
    (0, "D", VehicleState.DRIVING, True),
    (0, "R", VehicleState.DRIVING, True),
    (None, "D", VehicleState.DRIVING, True),
    (0, "P", VehicleState.PARKED, False),
    (0, "N", VehicleState.UNKNOWN, False),
    (0, None, VehicleState.UNKNOWN, False),
])
def test_tesla_adapter_uses_read_only_request(monkeypatch, speed, gear, state, in_gear):
    """Parse a realistic response without network or credentials."""
    def fake_urlopen(request, timeout):
        """Return synthetic drive data and inspect the outgoing request."""
        assert request.get_method() == "GET"
        assert request.full_url.endswith("/vehicle_data?endpoints=drive_state")
        assert timeout == 10
        body = {"response": {"drive_state": {"speed": speed, "shift_state": gear,
                                            "timestamp": int(NOW.timestamp() * 1000)}}}
        return BytesIO(json.dumps(body).encode())

    monkeypatch.setattr(vehicle_source, "urlopen", fake_urlopen)
    sample = vehicle_source.TeslaPollingSource("synthetic", "synthetic").read()
    assert sample is not None
    assert sample.state == state
    assert sample.in_gear_without_motion == in_gear
    assert sample.observed_at == NOW


def test_worker_delivers_queued_warning_after_stop(tmp_path, monkeypatch):
    """A completed session makes no vehicle requests but can deliver a queued warning."""
    path = tmp_path / "history.db"
    store = SQLiteStore(path)
    closing = NOW.replace(hour=17)
    before_close = closing - timedelta(seconds=10)
    store.set_monitoring(True, "monitor-on", before_close)
    store.process(TelemetrySample("moving", before_close, VehicleState.DRIVING), before_close, live=True)
    store.record_poll_health(False, before_close)
    store.record_poll_health(False, before_close)
    store.set_monitoring(False, "monitor-off", closing)

    class EndingTelegram(FakeTelegram):
        """Stop the worker when it next reads Telegram updates."""

        def call(self, method, **payload):
            """Capture sends and end the test at the first Telegram poll."""
            if method == "getUpdates":
                raise KeyboardInterrupt
            return super().call(method, **payload)

    class DisabledSource:
        """Fail the test if the worker attempts a vehicle poll."""

        def read(self):
            """Reject any attempt to poll after a manual stop."""
            pytest.fail("Vehicle polling must stop after /monitor off")

    client = EndingTelegram()
    monkeypatch.setattr(app, "TelegramClient", lambda _: client)
    monkeypatch.setattr(app, "TeslaPollingSource", lambda *_: DisabledSource())
    monkeypatch.setattr(app, "utc_now", lambda: closing)
    settings = Settings("123:synthetic", 11, 22, path, 120, 90, 30, False, "synthetic", "synthetic")
    with pytest.raises(KeyboardInterrupt):
        app.run(settings)
    assert any("Lost contact" in payload["text"] for _, payload in client.calls)
    assert store.due_warning(closing) is None
    with store.transaction() as db:
        drive, = db.execute("SELECT ended FROM drives").fetchall()
    assert drive["ended"] is None
