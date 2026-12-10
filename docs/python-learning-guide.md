# Python Learning Guide

## Obtain renewable Tesla credentials

[`scripts/tesla-authorize.py`](../scripts/tesla-authorize.py) is a standalone
setup helper. It requests `offline_access` along with the existing read scopes,
so Tesla can return a refresh token. It sends no vehicle request. The token
manager described below renews these credentials during enabled monitoring.

- `main()` uses `argparse` for `--save-env`, opens browser consent, and asks for
  the localhost callback URL. Run it from an interactive terminal on the Mac.
- `callback_code()` checks the registered redirect and the random `state` value.
  This prevents accepting a callback from a different authorisation attempt.
- `exchange_code()` uses `urllib` to exchange the approved code for tokens.
  `AuthorizationError` exposes a safe message rather than Tesla's response body.
- `credential_values()` checks both tokens and `expires_in`. Type hints describe
  inputs and the `dict[str, str]` output. `timedelta` adds the token lifetime to
  an aware UTC time. Checking `type(lifetime) is int` rejects booleans, which
  Python otherwise treats as integers.
- `save_env()` preserves unrelated settings and replaces the file using a
  temporary file in the same directory. `NamedTemporaryFile` creates it with
  owner-only permissions; `flush()` and `os.fsync()` write its contents before
  `Path.replace()` swaps it into place. `finally` removes a leftover temporary
  file if replacement fails. Symlink destinations are rejected.

For example, an invented response with `expires_in=3600` at
`2026-01-01T00:00:00+00:00` gives an expiry of `2026-01-01T01:00:00+00:00`.
Missing refresh tokens, invalid lifetimes and token newline characters are
rejected before the env file changes. The client secret is used for the exchange
but never saved. Do not debug by printing token dictionaries or callback URLs.

```sh
python3 scripts/tesla-authorize.py --save-env .env
python3 -m pytest -q tests/test_tesla_authorize.py
```

Expected output reports that credentials were saved and shows only access-token
expiry. The callback prompt is hidden because its URL contains a temporary
authorisation code.

[`tests/test_tesla_authorize.py`](../tests/test_tesla_authorize.py) covers callback
validation, synthetic token exchange, expiry validation, private error handling,
file permissions, preservation of unrelated settings, symlinks and failed writes.
It uses `monkeypatch` and `tmp_path`; it reads no real env file and contacts no
service. Exercise: add a test for duplicate `state` parameters, then explain why
the existing list comparison rejects them.

## Phase 2 polling trial

[`VehicleSource.read()`](../src/personal_automation/vehicle_source.py) defines
the input contract. It returns a timestamped `TelemetrySample` or `None`
when vehicle data is unavailable, or raises `TeslaAuthError` when authentication
prevents reading it. `TeslaPollingSource` implements it with a read-only HTTPS
request, with one retry after an HTTP 401 and token renewal. A future streaming adapter can feed timestamped
samples into the same drive tracker and manage its own connection health.

[`poll_once()`](../src/personal_automation/polling.py) processes one observation.
An authorised `/monitor on` enables polling at any hour, and `/monitor off`
stops it. The setting is saved in SQLite across restarts. A warning queued
during monitoring can still be delivered afterward.
A timeout or stale sample counts as a failure. A fresh reading in Drive or
Reverse without confirmed motion preserves an open journey, but starting a
journey requires a nonzero speed reading.

[`warning_after_failed_poll()`](../src/personal_automation/outage.py) returns
the last reliable state only at failure two. SQLite commits the failure count
and queued warning together. A fresh reading resets the failure count.
See the [polling tests](../tests/test_polling.py) for a failed poll followed by
fresh Park, warning deduplication across a restart, and a single end summary.

The trial accepts a Tesla user access token and VIN supplied privately
as `TESLA_ACCESS_TOKEN` and `TESLA_VIN`. Renewable configuration also supplies
the client ID, refresh token and aware UTC expiry. Live sessions record monitored journeys and use a
separate default database, `data/tesla.sqlite3` or `/data/tesla.sqlite3` in
the container. A Telegram send and its database update are separate, so a
crash between them can duplicate a delivered message.

## Automatic token refresh and authentication warnings

[`tesla_auth.py`](../src/personal_automation/tesla_auth.py) owns the OAuth lifecycle.
Its `Tokens` frozen dataclass groups access, refresh, expiry and blocked status.
`field(repr=False)` prevents credential values appearing in the generated
representation. The `FailureStatus` type uses `Literal` to describe three safe
categories: action required, temporary retry and credential storage failure.
`TeslaAuthError` carries only that category; response bodies and tokens never
become Telegram messages or exception text.

`TeslaTokenManager.get_token()` returns access when it is not due for renewal.
At expiry minus 60 seconds it sends a refresh grant. For example, an expiry of
11:00 UTC triggers renewal on a poll at or after 10:59 UTC. The new grant must
include both replacement tokens and a positive integer lifetime over 60 seconds.
Temporary failures pause vehicle reads and retry after at least 60 seconds;
numeric `Retry-After` is respected up to one day. Renewal can therefore miss
vehicle activity during a Tesla authentication outage.

```python
token = auth.get_token(now)
```

This returns a private string or raises `TeslaAuthError`. Never print the returned
string. `token_expiry()` can read a legacy JWT's unverified expiry as a scheduling
hint; it does not validate signatures or grant access. Only Tesla's response can
establish acceptance of a token.

`_load()` and `_save()` preserve rotated tokens in `tesla-tokens.json` beside
the database. The env values bootstrap the file; a SHA-256 fingerprint records
which bootstrap was used. The same bootstrap reuses newer saved tokens after a
restart. Deliberately replacing bootstrap credentials reseeds storage. SHA-256
here detects a configuration change; it does not encrypt secrets. The temporary
file has mode 0600 and is flushed, fsynced and atomically renamed. A failed save
retains new tokens in memory and retries disk storage before further use. Damaged
or symlinked storage raises a safe error instead of silently reverting to old
refresh tokens. This is for one worker only, not concurrent token rotation.

`reject()` persists permanent rejection for renewable credentials. Restarting
does not repeatedly submit the rejected grant. New browser authorisation and an
intentional env update are needed. Access-only setups remain supported but
cannot renew; expired or rejected access prompts an action-required warning.

[`poll_once()`](../src/personal_automation/polling.py) catches authentication
exceptions and calls [`SQLiteStore.record_authentication()`](../src/personal_automation/database.py).
The new singleton `authentication` table retains status and a warning deadline
across restarts. It does not close an open drive. A successful authenticated
vehicle response clears the incident, including when that response has missing
drive data. A network failure alone cannot establish recovery.

[`dispatch_authentication()`](../src/personal_automation/alerting.py) attempts one
Telegram warning per incident, retries failed delivery and continues delivering
queued warnings after `/monitor off`. There are no acknowledgement reminders for
this warning. `/status` shows the last authentication outcome independently from
the persisted monitoring switch and fresh vehicle-data availability.

Run the offline checks or set a breakpoint in `get_token()` using invented
credentials. Keep real token files and request bodies out of debug output:

```sh
python -m pytest -q tests/test_tesla_auth.py tests/test_config.py
```

[`test_tesla_auth.py`](../tests/test_tesla_auth.py) verifies rotation and restart,
deliberate reseeding, persistent rejection, temporary/network/malformed-response
failures, retry delays, disk failure, private errors, one retry on a vehicle 401,
warning deduplication and recovery, preservation of an open drive, and no Tesla
requests while monitoring is off. [`test_config.py`](../tests/test_config.py)
checks complete refresh configuration, timezone awareness and private repr.
Exercises: test a nonnumeric `Retry-After`, then test a corrupt saved expiry.

The atomic file change and Telegram send are not one transaction. A crash after
Tesla rotates tokens but before saving them may require reauthorisation; a crash
after Telegram accepts a warning but before SQLite commits may duplicate it.

`SQLiteStore.record_authentication()` also tracks an `action_queued` flag. A
transition from temporary `retrying` to permanent `action_required` queues one
follow-up even if the original warning was delivered. The flag survives restart
and resets only after authentication recovery, so intermediate status changes
cannot repeatedly rearm it. If the first warning was still pending, the pending
message instead becomes the action-required warning. Existing authentication
tables receive this column additively during store initialisation.
`test_authentication_escalation_follows_up_once` verifies delivery retries,
restart, deduplication and reset after recovery; the adjacent migration test
checks the earlier table layout.

Losing the token file can also lose the only usable refresh token. The env
bootstrap may already be consumed, requiring new browser authorisation.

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
