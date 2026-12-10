"""Persist preferences, observations, journeys and pending notifications."""

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from .domain import NotificationPolicy, OperationalMode, TelemetrySample, VehicleState
from .drive_history import detect_transition, distance_km, snapshot
from .mode import recording_policy
from .outage import warning_after_failed_poll
from .telemetry import normalise

SCHEMA = """
CREATE TABLE IF NOT EXISTS preferences (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    mode TEXT NOT NULL DEFAULT 'NORMAL',
    recording INTEGER NOT NULL DEFAULT 0,
    stable TEXT, latest TEXT, observed_at TEXT,
    telegram_offset INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO preferences(id) VALUES (1);
CREATE TABLE IF NOT EXISTS monitor (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    enabled_day TEXT, failures INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO monitor(id) VALUES (1);
CREATE TABLE IF NOT EXISTS authentication (
    id INTEGER PRIMARY KEY CHECK(id = 1), status TEXT NOT NULL DEFAULT 'unchecked',
    due TEXT, sent INTEGER NOT NULL DEFAULT 0,
    action_queued INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO authentication(id) VALUES (1);
CREATE TABLE IF NOT EXISTS outage_warnings (
    id TEXT PRIMARY KEY, state TEXT NOT NULL, due TEXT NOT NULL,
    expires TEXT NOT NULL, sent INTEGER NOT NULL DEFAULT 0,
    acknowledged INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, seen_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS drives (
    id TEXT PRIMARY KEY, started TEXT, ended TEXT, loan_started TEXT, monitoring_started TEXT,
    start_data TEXT, end_data TEXT, duration_seconds REAL, distance_km REAL,
    notification TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_drive ON drives((1)) WHERE ended IS NULL;
CREATE TABLE IF NOT EXISTS route_points (
    drive_id TEXT NOT NULL REFERENCES drives(id) ON DELETE CASCADE,
    observed_at TEXT NOT NULL, latitude REAL NOT NULL, longitude REAL NOT NULL,
    PRIMARY KEY(drive_id, observed_at)
);
CREATE TABLE IF NOT EXISTS alerts (
    id TEXT PRIMARY KEY, drive_id TEXT NOT NULL REFERENCES drives(id) ON DELETE CASCADE,
    kind TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'ACTIVE',
    due TEXT NOT NULL, expires TEXT NOT NULL, acknowledged_at TEXT,
    failures INTEGER NOT NULL DEFAULT 0, message_id INTEGER,
    UNIQUE(drive_id, kind)
);
"""


class SQLiteStore:
    """Keep each change atomic using short, separate SQLite connections."""

    def __init__(self, path: Path, *, stale_seconds: int = 120, ttl_seconds: int = 900,
                 route_points: bool = False) -> None:
        """Initialise the database and capture recording settings."""
        self.path = path
        self.stale_after = timedelta(seconds=stale_seconds)
        self.ttl = timedelta(seconds=ttl_seconds)
        self.route_points = route_points
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            if db.execute("PRAGMA user_version").fetchone()[0] not in (0, 1):
                raise ValueError("Unsupported database schema version")
            db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA + "\nPRAGMA user_version=1; COMMIT;")
            columns = {row[1] for row in db.execute("PRAGMA table_info(authentication)")}
            if "action_queued" not in columns:
                db.execute("ALTER TABLE authentication ADD COLUMN action_queued INTEGER NOT NULL DEFAULT 0")

    @contextmanager
    def transaction(self):
        """Open one write transaction and close its connection afterwards."""
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            yield db

    def status(self) -> dict:
        """Return the singleton preference and vehicle state record."""
        with self.transaction() as db:
            return dict(db.execute("SELECT * FROM preferences").fetchone())

    def set_offset(self, offset: int) -> None:
        """Persist the next Telegram update to receive."""
        with self.transaction() as db:
            db.execute("UPDATE preferences SET telegram_offset=?", (offset,))

    def monitoring_enabled(self) -> bool:
        """Read the manual setting, ignoring legacy date-based sessions."""
        with self.transaction() as db:
            return db.execute("SELECT enabled_day FROM monitor").fetchone()[0] == "manual"

    def authentication_status(self) -> dict:
        """Read the last authentication result and durable warning delivery state."""
        with self.transaction() as db:
            return dict(db.execute("SELECT * FROM authentication").fetchone())

    def record_authentication(self, status: str, now: datetime) -> None:
        """Queue an incident warning and at most one escalation requiring new login."""
        if status not in {"ok", "action_required", "retrying", "storage_error"}:
            raise ValueError("Invalid authentication status")
        with self.transaction() as db:
            previous = db.execute("SELECT status, action_queued FROM authentication").fetchone()
            if status == "ok":
                db.execute("UPDATE authentication SET status='ok', due=NULL, sent=0, action_queued=0")
            else:
                db.execute("UPDATE authentication SET status=?", (status,))
                escalation = (previous["status"] == "retrying" and status == "action_required"
                              and not previous["action_queued"])
                if previous["status"] in {"ok", "unchecked"} or escalation:
                    db.execute("UPDATE authentication SET due=?, sent=0", (now.isoformat(),))
                if status == "action_required":
                    db.execute("UPDATE authentication SET action_queued=1")
                db.execute("UPDATE preferences SET latest='UNKNOWN'")
                db.execute("UPDATE monitor SET failures=0")
                db.execute("DELETE FROM outage_warnings WHERE sent=0")

    def authentication_delivery(self, due: datetime, sent: bool) -> None:
        """Record one warning send or retain it for a delayed Telegram retry."""
        with self.transaction() as db:
            db.execute("UPDATE authentication SET due=?, sent=? WHERE status NOT IN ('ok', 'unchecked')",
                       (due.isoformat(), sent))

    def set_monitoring(self, enabled: bool, event_id: str, now: datetime) -> None:
        """Save a manual start or stop once for each Telegram command."""
        with self.transaction() as db:
            if db.execute("INSERT OR IGNORE INTO events VALUES (?, ?)", (event_id, now.isoformat())).rowcount:
                db.execute("UPDATE monitor SET enabled_day=?", ("manual" if enabled else None,))

    def record_poll_health(self, fresh: bool, now: datetime) -> None:
        """Track consecutive failures and enqueue an outage warning atomically."""
        with self.transaction() as db:
            if fresh:
                db.execute("UPDATE monitor SET failures=0")
                db.execute("DELETE FROM outage_warnings WHERE sent=0")
                return
            db.execute("UPDATE preferences SET latest='UNKNOWN'")
            failures = db.execute("SELECT failures FROM monitor").fetchone()[0] + 1
            db.execute("UPDATE monitor SET failures=?", (failures,))
            stable = db.execute("SELECT stable FROM preferences").fetchone()[0]
            warning = warning_after_failed_poll(VehicleState(stable) if stable else None, failures)
            if warning is not None:
                db.execute("INSERT INTO outage_warnings(id, state, due, expires) VALUES (?, ?, ?, ?)",
                           (uuid4().hex, warning, now.isoformat(), (now + self.ttl).isoformat()))

    def due_warning(self, now: datetime) -> dict | None:
        """Read one unsent warning that remains within its delivery window."""
        with self.transaction() as db:
            row = db.execute("SELECT * FROM outage_warnings WHERE sent=0 AND due<=? AND expires>? "
                             "ORDER BY due LIMIT 1", (now.isoformat(), now.isoformat())).fetchone()
            return dict(row) if row else None

    def update_warning(self, warning_id: str, due: datetime, sent: bool) -> None:
        """Record a successful warning delivery or a transport retry."""
        with self.transaction() as db:
            db.execute("UPDATE outage_warnings SET due=?, sent=? WHERE id=?", (due.isoformat(), sent, warning_id))

    def acknowledge_warning(self, warning_id: str) -> str:
        """Acknowledge a delivered driving outage without scheduling reminders."""
        with self.transaction() as db:
            changed = db.execute("UPDATE outage_warnings SET acknowledged=1 "
                                 "WHERE id=? AND sent=1 AND state='DRIVING'", (warning_id,)).rowcount
            return "ACKNOWLEDGED" if changed else "UNAVAILABLE"

    def set_preferences(self, now: datetime, *, mode: OperationalMode | None = None,
                        recording: bool | None = None, event_id: str | None = None) -> str:
        """Apply a preference and preserve or promote an existing drive."""
        stamp = now.astimezone(UTC).isoformat()
        with self.transaction() as db:
            if event_id and not db.execute("INSERT OR IGNORE INTO events VALUES (?, ?)",
                                           (event_id, stamp)).rowcount:
                return "Preferences already saved."
            prefs = db.execute("SELECT * FROM preferences").fetchone()
            new_mode = mode if mode is not None else OperationalMode(prefs["mode"])
            new_recording = bool(prefs["recording"]) if recording is None else recording
            db.execute("UPDATE preferences SET mode=?, recording=?", (new_mode, new_recording))
            record, policy = recording_policy(new_mode, new_recording)
            drive = db.execute("SELECT * FROM drives WHERE ended IS NULL").fetchone()
            if drive and policy == NotificationPolicy.START_AND_END_WITH_ACK and not drive["loan_started"]:
                db.execute("UPDATE drives SET notification=?, loan_started=? WHERE id=?",
                           (policy, stamp, drive["id"]))
                return "Current drive will receive an end alert."
            if record and not drive and prefs["latest"] == VehicleState.DRIVING and prefs["observed_at"]:
                age = now - datetime.fromisoformat(prefs["observed_at"])
                if age < self.stale_after:
                    db.execute("INSERT INTO drives(id, notification, loan_started, monitoring_started) "
                               "VALUES (?, ?, ?, ?)",
                               (uuid4().hex, policy, stamp if new_mode == OperationalMode.LOAN_MONITORING else None,
                                stamp))
                    return "Recording began mid-drive. Start details are unavailable."
            return "Preferences saved."

    def process(self, sample: TelemetrySample, now: datetime, *, live: bool = False) -> bool:
        """Apply one new sample and commit its journey and alerts together."""
        sample = normalise(sample, now, self.stale_after)
        stamp = sample.observed_at.isoformat()
        with self.transaction() as db:
            prefs = db.execute("SELECT * FROM preferences").fetchone()
            if prefs["observed_at"] and stamp < prefs["observed_at"]:
                return False
            if not db.execute("INSERT OR IGNORE INTO events VALUES (?, ?)",
                              (sample.event_id, now.isoformat())).rowcount:
                return False
            drive = db.execute("SELECT * FROM drives WHERE ended IS NULL").fetchone()
            if sample.state == VehicleState.UNKNOWN or (sample.in_gear_without_motion and not drive):
                db.execute("UPDATE preferences SET latest=?, observed_at=?", (VehicleState.UNKNOWN, stamp))
                return True
            changed = detect_transition(prefs["stable"], sample.state)
            db.execute("UPDATE preferences SET stable=?, latest=?, observed_at=?",
                       (sample.state, sample.state, stamp))
            if (changed or live) and sample.state == VehicleState.DRIVING and not drive:
                record, policy = recording_policy(OperationalMode(prefs["mode"]), bool(prefs["recording"]))
                if live:
                    record, policy = True, NotificationPolicy.START_AND_END_WITH_ACK
                if record:
                    drive_id = uuid4().hex
                    loan = policy == NotificationPolicy.START_AND_END_WITH_ACK
                    db.execute("INSERT INTO drives(id, started, start_data, notification, loan_started) "
                               "VALUES (?, ?, ?, ?, ?)",
                               (drive_id, stamp, json.dumps(snapshot(sample)), policy, stamp if loan else None))
                    if loan:
                        self._alert(db, drive_id, "START", now)
                    drive = db.execute("SELECT * FROM drives WHERE id=?", (drive_id,)).fetchone()
            if drive and changed and sample.state == VehicleState.PARKED:
                self._finish(db, drive, sample, now, live=live)
            if drive and sample.state == VehicleState.DRIVING and self.route_points and sample.latitude is not None:
                db.execute("INSERT OR IGNORE INTO route_points VALUES (?, ?, ?, ?)",
                           (drive["id"], stamp, sample.latitude, sample.longitude))
            return True

    def _finish(self, db: sqlite3.Connection, drive: sqlite3.Row, sample: TelemetrySample,
                now: datetime, *, live: bool = False) -> None:
        """Store measured endpoints and create the Loan end alert if enabled."""
        start = json.loads(drive["start_data"] or "{}")
        duration = None
        if drive["started"] is not None:
            duration = (sample.observed_at - datetime.fromisoformat(drive["started"])).total_seconds()
        db.execute("UPDATE drives SET ended=?, end_data=?, duration_seconds=?, distance_km=? WHERE id=?",
                   (sample.observed_at.isoformat(), json.dumps(snapshot(sample)), duration,
                    distance_km(start.get("odometer_km"), sample.odometer_km), drive["id"]))
        if drive["notification"] == NotificationPolicy.START_AND_END_WITH_ACK:
            db.execute("UPDATE alerts SET status='SUPERSEDED' WHERE drive_id=? AND kind='START' AND status='ACTIVE'",
                       (drive["id"],))
            self._alert(db, drive["id"], "LIVE_END" if live else "END", now)

    def _alert(self, db: sqlite3.Connection, drive_id: str, kind: str, now: datetime) -> None:
        """Insert at most one notification of this kind for the drive."""
        db.execute("INSERT OR IGNORE INTO alerts(id, drive_id, kind, due, expires) VALUES (?, ?, ?, ?, ?)",
                   (uuid4().hex, drive_id, kind, now.isoformat(), (now + self.ttl).isoformat()))

    def expire(self, now: datetime) -> None:
        """Mark active alerts past their deadline as expired."""
        with self.transaction() as db:
            db.execute("UPDATE alerts SET status='EXPIRED' WHERE status='ACTIVE' AND expires<=?",
                       (now.isoformat(),))

    def due(self, now: datetime) -> list[dict]:
        """Return due active alerts and the journey details for formatting."""
        self.expire(now)
        with self.transaction() as db:
            rows = db.execute("SELECT alerts.*, drives.started, drives.ended, drives.loan_started, "
                              "drives.duration_seconds, drives.distance_km, drives.start_data, drives.end_data "
                              "FROM alerts JOIN drives ON drives.id=alerts.drive_id "
                              "WHERE alerts.status='ACTIVE' AND due<=? ORDER BY due LIMIT 20", (now.isoformat(),))
            return [dict(row) for row in rows]

    def delivery(self, alert_id: str, due: datetime, failures: int, message_id: int | None) -> None:
        """Reschedule a send without reopening a terminal alert."""
        with self.transaction() as db:
            db.execute("UPDATE alerts SET due=?, failures=?, message_id=COALESCE(?, message_id), "
                       "status=CASE WHEN kind='LIVE_END' AND ? IS NOT NULL THEN 'DELIVERED' ELSE status END "
                       "WHERE id=? AND status='ACTIVE'", (due.isoformat(), failures, message_id, message_id, alert_id))

    def acknowledge(self, alert_id: str, now: datetime) -> str:
        """Acknowledge idempotently and return the current status."""
        self.expire(now)
        with self.transaction() as db:
            db.execute("UPDATE alerts SET status='ACKNOWLEDGED', acknowledged_at=? "
                       "WHERE id=? AND status='ACTIVE'", (now.isoformat(), alert_id))
            row = db.execute("SELECT status FROM alerts WHERE id=?", (alert_id,)).fetchone()
            return row["status"] if row else "UNAVAILABLE"

    def purge(self, now: datetime, summary_days: int, route_days: int) -> None:
        """Remove one batch of eligible summaries, points and old dedupe IDs."""
        with self.transaction() as db:
            db.execute("DELETE FROM outage_warnings WHERE expires<?", ((now - timedelta(days=2)).isoformat(),))
            db.execute("DELETE FROM route_points WHERE rowid IN (SELECT route_points.rowid "
                       "FROM route_points JOIN drives ON drives.id=drive_id WHERE ended IS NOT NULL "
                       "AND route_points.observed_at<? LIMIT 500)",
                       ((now - timedelta(days=route_days)).isoformat(),))
            db.execute("DELETE FROM drives WHERE id IN (SELECT id FROM drives WHERE ended<? "
                       "AND NOT EXISTS (SELECT 1 FROM alerts WHERE drive_id=drives.id AND status='ACTIVE') LIMIT 100)",
                       ((now - timedelta(days=summary_days)).isoformat(),))
            db.execute("DELETE FROM events WHERE id IN (SELECT id FROM events WHERE seen_at<? LIMIT 500)",
                       ((now - timedelta(days=2)).isoformat(),))
