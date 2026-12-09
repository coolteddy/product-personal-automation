# Python Learning Guide

## Phase 2 polling trial

[`VehicleSource.read()`](../src/personal_automation/vehicle_source.py) defines
the input contract. It returns a timestamped `TelemetrySample` or `None`
when data is unavailable. `TeslaPollingSource` implements it with one
read-only HTTPS request. A future streaming adapter can feed timestamped
samples into the same drive tracker and manage its own connection health.

[`monitoring_active()` and `poll_once()`](../src/personal_automation/polling.py)
check the London date and time and process one observation. An authorised
`/monitor on` enables today's session before 18:00, and `/monitor off`
stops it. A warning queued during monitoring can still be delivered afterward.
A timeout or stale sample counts as a failure. A fresh reading in Drive or
Reverse without confirmed motion preserves an open journey, but starting a
journey requires a nonzero speed reading.

[`warning_after_failed_poll()`](../src/personal_automation/outage.py) returns
the last reliable state only at failure two. SQLite commits the failure count
and queued warning together. A fresh reading resets the failure count.
See the [polling tests](../tests/test_polling.py) for a failed poll followed by
fresh Park, warning deduplication across a restart, and a single end summary.

The trial uses an existing Tesla user access token and VIN supplied privately
as `TESLA_ACCESS_TOKEN` and `TESLA_VIN`. Refresh-token support and a live
vehicle test are pending. Live sessions record monitored journeys and use a
separate default database, `data/tesla.sqlite3` or `/data/tesla.sqlite3` in
the container. A Telegram send and its database update are separate, so a
crash between them can duplicate a delivered message.

## Read the Phase 1 implementation

After [installing the project](../README.md#quick-start), run `python -m personal_automation`. For a live manual mock session,
provide `TELEGRAM_BOT_TOKEN`, `TELEGRAM_AUTHORIZED_USER_ID`, and
`TELEGRAM_AUTHORIZED_CHAT_ID` privately in the process environment.
Python reads the environment directly. Run the offline checks with
`python -m pytest -q` in the same environment.

| File | What to read and why |
|---|---|
| [domain.py](../src/personal_automation/domain.py) | `TelemetrySample` groups typed input in a frozen dataclass. Optional values default to `None`. |
| [telemetry.py](../src/personal_automation/telemetry.py) | `normalise()` converts aware timestamps to UTC and drops invalid measurements. A stale parked sample becomes `UNKNOWN`. A naive timestamp raises `ValueError`. |
| [drive_history.py](../src/personal_automation/drive_history.py) | `detect_transition()` compares known states. `distance_km()` preserves measured zero. `london_time()` converts UTC at the display boundary. |
| [mode.py](../src/personal_automation/mode.py) | `recording_policy()` maps two preferences to a recording flag and a notification enum. Normal recording stays off until explicitly enabled. |
| [database.py](../src/personal_automation/database.py) | `SQLiteStore.process()` commits dedupe, state, history and queued alerts together. `set_preferences()` promotes the same open drive. `purge()` removes bounded batches of old data. |
| [config.py](../src/personal_automation/config.py) | `Settings.from_env()` converts environment strings into typed settings. Credentials and IDs are omitted from the dataclass representation. |
| [mock_source.py](../src/personal_automation/mock_source.py) | `short_journey()` returns three synthetic samples with a measured zero-distance trip. `mock_sample()` supplies the manual command input. |
| [telegram.py](../src/personal_automation/telegram.py) | `TelegramClient.call()` sends JSON over HTTPS and converts HTTP failures to a safe `TelegramError`. |
| [alerting.py](../src/personal_automation/alerting.py) | `dispatch_once()` sends one due alert and schedules the next deadline. Passing in a clock makes time-based tests fast. |
| [app.py](../src/personal_automation/app.py) | `handle_update()` checks the sender and chat before commands. `run()` interleaves polling, dispatch and cleanup in a single synchronous loop. |

For an example of a value that can be missing, try
`distance_km(100, 100)`, which returns `0`, and
`distance_km(None, 100)`, which returns `None`. The first is a measurement.
The second means there was no starting reading. The end-alert formatter keeps
that distinction visible.

Start debugging with a single test, for example
`python -m pytest -k promotion -x --pdb`.
Set a breakpoint in `SQLiteStore.set_preferences()` or
`dispatch_once()` to inspect one operation without running the service loop.
The [monitoring tests](../tests/test_monitoring.py) cover Normal privacy, a
short trip, mid-drive promotion, replay, stale signals, restart, authorised
acknowledgement, reminders, supersession, retention and GMT/BST display.
As an exercise, add a case where the odometer decreases and verify the end
alert displays distance as unavailable.

## Vehicle states

[`VehicleState`](../src/personal_automation/domain.py) groups the three states
our mock vehicle can report. It uses Python's built-in `StrEnum`, so each
member has a name in code and a string value. For example,
`VehicleState("DRIVING")` returns `VehicleState.DRIVING`. An unrecognised
value such as `"FLYING"` raises `ValueError`. `UNKNOWN` is a valid state
that means we cannot currently tell whether the vehicle is parked or driving.

## Operating modes

[`OperationalMode`](../src/personal_automation/domain.py) represents the
user's selected setting. For example, `OperationalMode("NORMAL")` returns
`OperationalMode.NORMAL`. A vehicle can report `DRIVING` in either mode.

## Running the package

[`__main__.py`](../src/personal_automation/__main__.py) is the entry point for
`python -m personal_automation`. It calls `main()`, which loads
settings and starts the service. The `-> None` hint means `main()` returns no value.
The `if __name__ == "__main__":` guard runs `main()` when Python executes the
file as the entry point and lets you import the function on its own.

## Reading the types and transactions

Type hints describe what functions expect and return. The telemetry normaliser
still validates sample values at runtime. Frozen dataclasses help keep the
original sample unchanged while normalisation creates a replacement.

SQLite transactions commit as a group. If a statement raises, the transaction
rolls back. Look at `SQLiteStore.process()` to see why the event ID and the
drive change belong together. Telegram delivery happens separately, which
allows a retry if the send result never reaches SQLite.

## 6. Exercises for the learner

These are sequenced so each can be attempted after its associated milestone:

1. Add a parameterised transition test before changing any production logic.
2. Implement a parser that maps case-insensitive input to `VehicleState` while
   rejecting whitespace-only and unknown values.
3. Write the three-row recording policy as parameterised tests, then implement
   the smallest function that makes them pass.
4. Add a future `END_ONLY` enum value in a test branch and identify which code
   remains unchanged because notification policy is not a Boolean.
5. Add a zero-distance mock journey and prove it is stored rather than filtered.
6. Add a SQLite query that lists active alerts without exposing raw SQL outside
   the store.
7. Write a fake clock and advance it by 59, then 1, seconds to test a reminder.
8. Add jitter to **failure** backoff while keeping the required successful
   reminder cadence at 60 seconds; prove the bounds with tests.
9. Add a `/status` response that reveals mode/state but no private route,
   secret, or internal path, then test unauthorised access first.
10. Simulate a crash after Telegram accepts a send but before delivery success is
   recorded, and explain why the recovery produces at-least-once behaviour.
11. Test that retention deletes an old completed route while preserving an older
    incomplete drive.
12. Draft (but do not implement) a second observation source protocol for Fleet
   Telemetry and compare it with polling.

## 7. Mentoring review questions

At each implementation milestone, review these questions:

- Which function owns this invariant, and can two layers disagree about it?
- Is the operation pure, durable, or an external side effect?
- What happens if the process stops immediately before or after this line?
- Can a test control time and network behaviour without sleeping or connecting?
- Does this exception represent a user input, a transient system condition, or
  a programming defect?
- Could any input, output, repr, traceback, or log expose personal data?
- With personal recording off, can optional journey data cross the persistence
  boundary anywhere on this path?
- Does `0` mean a measured zero, or did someone accidentally use it for missing?
- Is an abstraction solving a current test/design problem, or only a possible
  future one?
