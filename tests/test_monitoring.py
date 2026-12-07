"""Exercise mock trips and alerts without calling an external service."""

from datetime import UTC, datetime, timedelta

from personal_automation.alerting import dispatch_once
from personal_automation.app import handle_update
from personal_automation.config import Settings
from personal_automation.database import SQLiteStore
from personal_automation.domain import OperationalMode, TelemetrySample, VehicleState
from personal_automation.drive_history import london_time
from personal_automation.mock_source import short_journey
from personal_automation.telegram import TelegramError

NOW = datetime(2026, 7, 1, tzinfo=UTC)


class FakeTelegram:
    """Capture requests and optionally simulate a rate limit."""

    def __init__(self, retry_after=0):
        """Start with an empty request list."""
        self.calls = []
        self.retry_after = retry_after

    def call(self, method, **payload):
        """Record a request and return a synthetic message ID."""
        self.calls.append((method, payload))
        if self.retry_after:
            raise TelegramError(self.retry_after)
        return {"message_id": 1}


def test_normal_privacy_and_zero_distance(tmp_path):
    """Normal recording is opt-in and retains a measured zero."""
    store = SQLiteStore(tmp_path / "history.db")
    for sample in short_journey(NOW):
        store.process(sample, sample.observed_at)
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM drives").fetchone()[0] == 0
    store.set_preferences(NOW + timedelta(seconds=5), recording=True)
    for sample in short_journey(NOW + timedelta(minutes=1)):
        sample = TelemetrySample("second-" + sample.event_id, sample.observed_at, sample.state,
                                 odometer_km=sample.odometer_km)
        store.process(sample, sample.observed_at)
    with store.transaction() as db:
        drive = db.execute("SELECT * FROM drives").fetchone()
        assert drive["distance_km"] == 0
        assert drive["duration_seconds"] == 3
        assert db.execute("SELECT count(*) FROM alerts").fetchone()[0] == 0


def test_promotion_restart_and_replay(tmp_path):
    """Promotion keeps one drive and creates only its end alert."""
    path = tmp_path / "history.db"
    store = SQLiteStore(path)
    begin, start, end = short_journey(NOW)
    store.set_preferences(NOW, recording=True)
    store.process(begin, begin.observed_at)
    store.process(start, start.observed_at)
    activated = NOW + timedelta(seconds=2)
    store.set_preferences(activated, mode=OperationalMode.LOAN_MONITORING)
    store = SQLiteStore(path)
    assert not store.process(start, activated)
    assert store.process(end, end.observed_at)
    assert not store.process(end, end.observed_at)
    alert, = store.due(end.observed_at)
    assert alert["kind"] == "END"
    assert alert["started"] == start.observed_at.isoformat()
    assert alert["loan_started"] == activated.isoformat()
    assert alert["end_data"].endswith('"battery_percent": null}')


def test_stale_and_incomplete_drive(tmp_path):
    """Stale data leaves the drive open and missing start fields stay null."""
    store = SQLiteStore(tmp_path / "history.db", stale_seconds=10)
    store.process(TelemetrySample("baseline", NOW, VehicleState.DRIVING), NOW)
    store.set_preferences(NOW, mode=OperationalMode.LOAN_MONITORING)
    later = NOW + timedelta(seconds=20)
    store.process(TelemetrySample("stale", NOW, VehicleState.PARKED), later)
    assert store.status()["latest"] == "UNKNOWN"
    assert not store.due(later)
    store.process(TelemetrySample("fresh", later, VehicleState.PARKED), later)
    alert, = store.due(later)
    assert alert["started"] is None
    assert alert["duration_seconds"] is None
    assert alert["distance_km"] is None


def test_reminder_and_authorised_acknowledgement(tmp_path):
    """A rate limit delays delivery and only the authorised user can stop it."""
    path = tmp_path / "history.db"
    store = SQLiteStore(path)
    settings = Settings("123:synthetic", 11, 22, path, 120, 90, 30, False)
    store.set_preferences(NOW, mode=OperationalMode.LOAN_MONITORING)
    begin, start, _ = short_journey(NOW)
    store.process(begin, NOW)
    store.process(start, start.observed_at)
    clock_time = start.observed_at
    client = FakeTelegram(retry_after=70)
    dispatch_once(store, client, 22, lambda: clock_time)
    assert not store.due(clock_time + timedelta(seconds=69))
    client.retry_after = 0
    clock_time += timedelta(seconds=70)
    dispatch_once(store, client, 22, lambda: clock_time)
    assert not store.due(clock_time + timedelta(seconds=59))
    clock_time += timedelta(seconds=60)
    alert, = store.due(clock_time)
    callback = {"id": "fake", "from": {"id": 99}, "message": {"chat": {"id": 22}},
                "data": f"ack:v1:{alert['id']}"}
    handle_update({"callback_query": callback}, store, client, settings, clock_time)
    assert store.due(clock_time)
    callback["from"]["id"] = 11
    callback["message"]["chat"]["id"] = 99
    handle_update({"callback_query": callback}, store, client, settings, clock_time)
    assert store.due(clock_time)
    callback["message"]["chat"]["id"] = 22
    handle_update({"callback_query": callback}, store, client, settings, clock_time)
    assert not store.due(clock_time)
    assert store.acknowledge(alert["id"], clock_time) == "ACKNOWLEDGED"


def test_retention_and_supersession(tmp_path):
    """A completed drive supersedes its start alert and ages out with its route."""
    store = SQLiteStore(tmp_path / "history.db", route_points=True)
    store.set_preferences(NOW, mode=OperationalMode.LOAN_MONITORING)
    for sample in short_journey(NOW):
        store.process(sample, sample.observed_at)
    with store.transaction() as db:
        assert db.execute("SELECT status FROM alerts WHERE kind='START'").fetchone()[0] == "SUPERSEDED"
    store.expire(NOW + timedelta(days=31))
    store.purge(NOW + timedelta(days=31), 90, 30)
    store.purge(NOW + timedelta(days=91), 90, 30)
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM drives").fetchone()[0] == 0
    assert london_time(NOW.isoformat()).endswith("BST")
    assert london_time(NOW.replace(month=1).isoformat()).endswith("GMT")
