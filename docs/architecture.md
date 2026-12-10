# Architecture

## 1. Scope and design intent

Phase 1 is a single-process Python service that turns simulated Tesla vehicle
observations into an optional private drive history and, in Loan Monitoring
Mode, durable Telegram alerts. It is intentionally a modular monolith: one
deployable service, one local SQLite database, and clear internal interfaces.
This keeps operations simple on a small OCI VM while preserving seams for
replacing the mock source with Tesla Fleet Telemetry later.

This design does **not** connect to Tesla, deploy infrastructure, or create a
GitHub repository. Mock journeys may contain synthetic coordinates, odometer
values, and battery values. Real journey data is future runtime data only and
must never enter Git, images, CI fixtures, artifacts, or logs. The project is
treated as public per the final project instruction, despite the earlier
reference to a private repository.

## 2. Requirements interpretation and approval assumptions

The following decisions make unspecified behaviour explicit. They should be
confirmed or changed before implementation.

| Topic | Proposed Phase 1 behaviour | Reason |
|---|---|---|
| Vehicle scope | One logical mock vehicle | The requirements describe one Model Y; avoids premature multi-vehicle design. |
| Operating mode | Persist `NORMAL` or `LOAN_MONITORING`; default to `NORMAL` | Mode is explicitly selected, never inferred from driving behaviour. |
| Personal recording | Independent persisted `ON`/`OFF`; default `OFF` | Normal personal drives remain private unless the owner explicitly opts in. |
| Notification policy | Store an explicit policy separately from mode/recording; Phase 1 supports `NONE` and `START_AND_END_WITH_ACK` | Future Normal alerts can be added without changing the drive model. |
| Normal Mode | With personal recording off, store no journey; with it on, record with notification policy `NONE` | Separates optional history from notifications. |
| Loan Monitoring Mode | Always record with `START_AND_END_WITH_ACK` | Loan monitoring must remain effective regardless of personal-recording preference. |
| Mid-drive recording/Loan activation | If no drive is recorded, create an explicitly incomplete journey; if a Normal personal drive is already recorded, preserve its genuine start and promote that same drive to Loan monitoring | Do not duplicate the journey, invent a start, or rewrite its history. |
| Alert on mid-drive promotion | Send no retrospective start alert; send the acknowledged/reminded end alert when the promoted drive ends | Loan monitoring was not active at the genuine start event. |
| Recording/Loan disabled during a recorded drive | The drive retains its captured policy until it ends | Avoid truncated journeys and unmatched end-alert policy. |
| Initial observation | Establish a baseline; do not alert | Startup should not invent a transition. |
| `UNKNOWN` | Persist it as the latest raw observation, but retain the last stable (`PARKED`/`DRIVING`) state | A temporary data gap should not hide the next meaningful transition. |
| Transition after `UNKNOWN` | Compare the next stable state with the last stable state | `PARKED -> UNKNOWN -> DRIVING` produces one detected start; policy decides whether to record/alert. |
| Repeated same state | Persist/deduplicate the observation; create no alert | Prevent alert noise. |
| Short/zero-distance drive | Retain it; never use rounded distance as a deletion/filter rule | Odometer resolution can make a real short journey display as zero. |
| Missing signals | Store `NULL`/unavailable; never carry forward or fabricate GPS, odometer, battery, start, or end values | Preserves an honest distinction between zero and unknown. |
| Route points | Optional and disabled by default | Location trails are sensitive and create the largest storage volume. |
| Retention | Configurable; proposed defaults are 90 days for completed drive summaries and 30 days for route points | Balances usefulness, privacy, and storage. In-progress drives are never automatically purged. |
| Alert lifetime | Configurable, proposed default 15 minutes | “Until acknowledged or expired” needs an expiry definition. |
| Reminder interval | Configurable for tests; exactly 60 seconds by default | Meets the requirement without slow tests. |
| Send failures | Retry with bounded backoff; 60-second reminders start after a successful send | Distinguishes transport recovery from reminder cadence. |
| Time | Store and compare aware UTC timestamps; format user text with `Europe/London` via `zoneinfo` | Handles GMT/BST without changing stored data. |
| Telegram access | Require both an exact user ID and exact chat ID for commands and callbacks | A leaked bot username alone must not grant control. |
| Simulation | An authorised `/mock PARKED|DRIVING|UNKNOWN` command plus a deterministic in-process scenario source for tests/demos | Gives an observable manual workflow and reproducible tests without real telemetry. |
| Delivery semantics | At-least-once | Telegram send and SQLite commit cannot be one atomic transaction. |

## 3. Implementation

One synchronous worker interleaves outbound Telegram polling, due-alert delivery
and daily retention. It uses standard-library HTTP and SQLite. A slow request
can delay command handling or reminders. Reminders become due 60 seconds after
a successful send.

| Module | Responsibility |
|---|---|
| `config.py` | `Settings.from_env()` reads private runtime settings. |
| `tesla_auth.py` | `TeslaTokenManager` renews access and atomically persists rotated credentials beside the database. |
| `vehicle_source.py`, `polling.py` | Read vehicle data through the source boundary and distinguish authentication failure from missing telemetry. |
| `domain.py`, `telemetry.py` | Define and normalise typed mock samples. Stale input becomes `UNKNOWN`. |
| `drive_history.py`, `mode.py` | Compare stable states, calculate distance and choose recording and notification policy. |
| `database.py` | `SQLiteStore` owns transactions, preferences, event deduplication, drives, alerts and retention. |
| `mock_source.py` | Build state-only mock inputs and the synthetic short journey. |
| `telegram.py` | `TelegramClient.call()` sends HTTPS requests with `urllib.request`. |
| `alerting.py` | `dispatch_once()` formats and sends one due alert and persists the next deadline. |
| `app.py`, `__main__.py` | Authorise updates and run the worker. |

SQLite stores current state and the Telegram cursor in `preferences`, bounded
dedupe metadata in `events`, and recorded history in `drives` and optional
`route_points`. The `alerts` table holds current delivery metadata. Each
sample commits state, journey changes and queued alerts together. The store
reopens the database after a restart and resumes pending work.

For the Phase 2 source, the `authentication` table separately stores the last
authentication outcome and one pending warning per incident. This additive
table is created for existing version-1 databases without changing journey
tables. The refresh token itself is never stored in journey rows: its private
file shares the persistent volume. Env bootstrap fingerprints prevent an
unchanged old env configuration from overwriting newer rotated credentials.
Monitoring off makes no Tesla requests, including renewal; queued Telegram
delivery remains active. See [ADR-0005](decisions/0005-tesla-token-lifecycle.md)
for storage, restart and single-worker tradeoffs.

If a temporary renewal incident escalates to an action-required login failure,
one follow-up is queued. An additive `action_queued` column prevents repeatedly
rearming it across restarts or intermediate failure states; authentication
recovery resets this marker.

An authorised mode change can promote an open recorded drive in the same
transaction that saves the preference. The end alert uses the original start.
An unacknowledged start alert is superseded when its drive ends. Expired alerts
stop sending. If Telegram accepts a send before SQLite records the result,
a restart may send the same alert again.

## 4. Security boundaries and credential handling

Trust boundaries are the public Telegram API, untrusted Telegram updates, the
service process, its private environment, and its private SQLite volume.

- `TELEGRAM_BOT_TOKEN`, authorised user ID, and authorised chat ID arrive only
  through runtime environment variables or a locally protected env file.
- `.env.example` will contain names and synthetic placeholders, never usable
  values. `.env`, databases, logs, backups, tokens, IDs, VINs, and location data
  are ignored by Git and excluded from container build context.
- Public CI uses a fake Telegram transport and temporary SQLite database. It
  uses obviously synthetic coordinates/identifiers, needs no production
  secrets, and makes no Telegram or Tesla call.
- Every command and callback is denied unless **both** IDs match. Callback data
  is parsed as untrusted input; acknowledgement is limited to an existing alert.
- SQL parameters are bound, not interpolated. Log fields are allow-listed and
  secrets are redacted. Raw Telegram update bodies, coordinates, route points,
  odometer values, battery values, and trip times are not logged.
- Normal Mode with personal recording off strips optional telemetry before the
  persistence boundary; it is not enough merely to hide it from a UI.
- Containers run as a non-root user with only the data directory writable.
- Telegram HTTPS protects transport to Telegram; no inbound public port or
  webhook is needed because Phase 1 uses outbound long polling.
- Anyone with host or OCI control can read process environment/database data;
  host hardening, patching, disk access, backups, and SSH policy remain operator
  responsibilities.

The fuller threat model is in [security.md](security.md).

## 5. Operational limitations

- This is not an anti-theft or safety system. Mock state is not vehicle truth.
- A network outage can delay both notifications and acknowledgements.
- At-least-once delivery permits a duplicate notification around a crash.
- SQLite and the single-replica model prioritise simplicity over high
  availability.
- A wrong host clock affects expiry and displayed timestamps; the host should
  run time synchronisation.
- Retaining the last stable state across `UNKNOWN` may report a transition that
  occurred at an unknown time. The alert should say “observed at”, not claim the
  exact physical transition time.
- A drive that spans stale telemetry may have a detected duration longer than
  the exact physical drive; missing start/end values remain explicitly unknown.
- Odometer precision may yield a zero stored distance for a real short journey;
  the record is retained.
- Telegram account/chat compromise is outside the application boundary.
- Removing the bot from the chat, rotating the token, or blocking the bot causes
  delivery failures until configuration is corrected.
- Backups can contain personal Telegram metadata and require private handling.

## 6. Future evolution

The mock source implements the same normalised source boundary as a later Tesla
adapter. Fleet Telemetry is the preferred future source for continuous drive
history, while real integration remains explicitly deferred.

Notification behaviour is also an extension boundary. Phase 1 implements only
`NONE` for Normal Mode and `START_AND_END_WITH_ACK` for Loan Monitoring. A later
approved change may allow Normal recorded drives to use `END_ONLY`,
`START_AND_END`, or `START_AND_END_WITH_ACK` without changing drive identity or
history storage. Detailed Normal end alerts require personal recording to be on;
otherwise duration, distance, battery, and genuine start data are intentionally
not retained.

Tesla currently documents streaming at 150,000 signals per US dollar and data
polling at 500 requests per US dollar, with a monthly $10 discount for individual
developers/small applications under the current billing rules. Its example
common telemetry configuration estimates about $0.00636 per driving hour.
Tesla explicitly recommends Fleet Telemetry rather than regularly polling
`vehicle_data` because telemetry is change-based, lower latency, avoids
unnecessary wakes, and is generally much cheaper.

Fleet Telemetry adds operational cost: a publicly reachable TLS server, virtual
key pairing/configuration, supported firmware, protobuf ingestion, monitoring,
and storage for frequent signals. Tesla documents buffering up to 5,000 messages
during connectivity loss and reconnect backoff, but gaps and invalid signal
values must still be handled. A billing-limit suspension removes telemetry
configurations, which then require restoration.

Polling is simpler because it is outbound-only, but snapshot intervals can miss
short journeys, frequent calls cost more, and poor polling can wake the vehicle.
It should be limited to controlled development, reconciliation, unsupported
fields, or fallback—not the primary continuous history mechanism. Pricing,
firmware support, scopes, and available signals must be rechecked against
official documentation immediately before implementation:

- <https://developer.tesla.com/>
- <https://developer.tesla.com/docs/fleet-api/billing-and-limits>
- <https://developer.tesla.com/docs/fleet-api/fleet-telemetry>
- <https://developer.tesla.com/docs/fleet-api/getting-started/best-practices>

Scheduling, stale-telemetry health, Android/Pixel Watch channels, Home Assistant,
Google Nest, and an isolated read-only AI agent should consume stable domain
events/services rather than receive database write access. Each addition gets a
separate threat review and ADR.
