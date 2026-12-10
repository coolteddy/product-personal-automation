# Implementation Plan

## 1. Delivery principles

- Work in small, reviewable increments after explicit Stage 2 approval.
- Before every increment, explain the exact files and behaviour, wait for
  explicit approval, implement only that increment, report results, and stop.
- Keep the runtime a modular monolith using standard-library HTTP.
- Write tests with each behaviour, not after the entire service.
- Update the Python learning guide and operational documentation in the same
  commit as the code they describe.
- Use synthetic IDs/coordinates/journeys, fake Telegram responses, and temporary
  SQLite files in public examples and CI.
- Do not create a GitHub remote, push commits, deploy to OCI, modify cloud
  infrastructure, or contact Tesla during these milestones.

Complexity estimates are engineering effort ranges, not delivery promises. They
assume one developer learning the code carefully and exclude review time.

## 2. Stage 1 — design and approval

### Milestone 0: architecture and Drive History baseline — completed in documentation

**Complexity:** Medium, approximately 3–5 focused hours of design/review.

Deliverables:

- Requirements interpretation, risks, assumptions, and reliability limitations.
- Proposed module/class/function map.
- Data flow, retry, deduplication, persistence, and restart design.
- Flexible Normal/Loan modes, optional personal recording, incomplete journeys,
  retention, route-point privacy, and Fleet Telemetry versus polling analysis.
- Security boundaries and initial threat model.
- Mermaid architecture, sequence, vehicle-state, and alert-state diagrams.
- Milestones, test strategy, deployment design, and learning roadmap.

**Approval checkpoint A:** The design must be approved before any Python
application work. The agreed baseline is:

1. Public repository is the final visibility choice.
2. One logical vehicle and one authorised user/chat are sufficient for Phase 1.
3. Normal Mode defaults to personal recording off. Personal recording can be
   explicitly enabled without enabling alerts.
4. Notification policy is separate from mode/recording. Phase 1 uses `NONE` for
   Normal and `START_AND_END_WITH_ACK` for Loan Monitoring.
5. A Normal recorded drive promoted to Loan retains its genuine start, records
   the Loan activation time, sends no retrospective start alert, and sends an
   acknowledged/reminded end alert.
6. The first stable state creates no journey/alert; `UNKNOWN` retains the last
   stable baseline and never fabricates missing data.
7. Short/zero-distance and incomplete journeys are retained honestly.
8. Route-point collection is optional and off by default.
9. Default alert expiry is 15 minutes; successful reminders occur every 60
   seconds.
10. Authorised mock commands and deterministic mock journeys are acceptable
   Phase 1 simulation interfaces.

## 3. Stage 2 implementation and remaining work

Milestones 1–5 describe the delivery sequence. The Python package, mock journey logic, SQLite persistence, Telegram adapter and offline tests are implemented. The current worker uses synchronous standard-library HTTP. Live Telegram verification, containers, public CI and release acceptance remain pending. The detailed milestone lists below also retain the original acceptance targets.

### Milestone 1: repository safety and project skeleton

**Complexity:** Small, approximately 2–4 hours.

Planned changes:

- Add `pyproject.toml`, `src/` layout, package entry point, lint/type/test tool
  configuration, `.gitignore`, and secret-free `.env.example`.
- Add typed settings validation and the UTC clock abstraction.
- Add configuration tests, including rejection/redaction of secrets and invalid
  retention/mode combinations.
- Update the learning guide with real source/test links.

Acceptance criteria:

- Python 3.12+ environment installs reproducibly.
- No network access is required for the unit tests.
- No real identifier, location, trip, database, or credential can enter the
  tracked/build context through normal project paths.
- Formatting, linting, type checking, and unit tests pass locally.

Suggested commit: `build: add safe typed python project skeleton`

### Milestone 2: domain, telemetry, and drive-state logic

**Complexity:** Medium, approximately 5–8 hours.

Planned changes:

- Implement typed enums/dataclasses for operating mode, recording preference,
  notification policy, vehicle state, telemetry sample, transition, drive,
  route point, and alert.
- Implement telemetry validation/freshness, transition detection, drive start/end
  rules, incomplete-start handling, duration, and unrounded odometer distance.
- Implement the policy matrix and mid-drive Normal-to-Loan promotion without a
  retrospective start alert.
- Add exhaustive pure unit tests for state/policy/missing-signal combinations.
- Expand the learning guide with code excerpts, inputs/outputs, and exercises.

Acceptance criteria:

- `UNKNOWN` never starts/ends a drive or supplies old optional values.
- First `DRIVING` baseline does not fabricate a journey.
- Short and zero-distance drives remain valid.
- Normal+off produces no journey; Normal+on records without alerts; Loan records
  and requests alerts.
- A recorded Normal drive promoted to Loan remains one drive and requests only
  its eventual end alert.
- Unit tests use no database, Telegram, Tesla, or real clock.

Suggested commit: `feat: model private drive history and recording policy`

### Milestone 3: SQLite drive persistence, deduplication, and retention

**Complexity:** Medium–Large, approximately 7–11 hours.

Planned changes:

- Add versioned schema migration(s), pragmas, parameterised queries, and store
  transaction methods.
- Atomically deduplicate observations, update minimal vehicle state, apply the
  privacy policy, create/complete drives, store optional route points, and
  create/supersede Loan alerts.
- Persist mode and personal-recording preference.
- Implement due/expiry/delivery/acknowledgement/update-offset operations.
- Implement configurable bounded retention that protects incomplete drives and
  active alerts.
- Add integration tests using a temporary on-disk database, including closing
  and reopening it to prove restart behaviour.
- Document backup/restore and schema inspection for learning.

Acceptance criteria:

- Replaying a source event cannot create another drive, route point, or alert.
- At most one drive is in progress for the Phase 1 vehicle.
- Normal+off never persists optional journey telemetry.
- Incomplete journeys, selected mode, recording preference, and alert state
  survive a close/reopen restart.
- Acknowledgement is conditional and idempotent.
- Active/acknowledged/superseded/expired state and polling offset survive restart.
- Overdue unexpired alerts and already expired alerts are distinguished.
- Retention deletes only eligible completed history and cascades safely.

Suggested commit: `feat: persist deduplicated drive history in sqlite`

### Milestone 4: Telegram modes, alerts, and access control

**Complexity:** Medium, approximately 5–8 hours.

Planned changes:

- Implement the narrow Bot API client with timeouts, redacted errors, and an
  injectable fake transport.
- Implement strict user/chat authorisation and command/callback parsing.
- Implement `/mode normal|loan`, `/recording on|off`, `/status`, mock commands,
  drive-start/end text, and inline Acknowledge buttons.
- Keep notification policy typed and internal; future Normal alert commands are
  documented extension points, not implemented in Phase 1.
- Add update handler tests for allowed and denied combinations, malformed
  callbacks, idempotent acknowledgement, and API error classification.
- Use a local fake Telegram API in integration tests; public CI has no token.

Acceptance criteria:

- Wrong user, wrong chat, and both wrong always cause no state mutation.
- Mode/recording changes are explicit, durable, and never inferred from driving.
- A mid-drive promotion confirmation states that the end will be alerted and
  does not claim a start alert was sent.
- Missing telemetry is displayed as “unavailable”, never as zero.
- Callback payload is versioned and size/format validated.
- Tests prove the bot token never appears in logs or raised safe exceptions.
- No live Telegram request occurs in automated tests.

Suggested commit: `feat: add authorised loan monitoring controls`

**Optional approval checkpoint B:** Before any manual test using the real bot,
review the exact commands, environment variables, and test steps. A real-bot
test is not required to complete mock CI.

### Milestone 5: orchestration, mock journeys, and retry workflow

**Complexity:** Medium–Large, approximately 6–10 hours.

Planned changes:

- Compose poller, telemetry normaliser, mock journey source, drive tracker,
  mode service, retention service, and alert dispatcher.
- Implement configurable 60-second reminder cadence, 15-minute default expiry,
  failure backoff, graceful shutdown, and startup recovery.
- Add deterministic fake-clock tests for retry and expiry; do not make tests
  sleep for 60 seconds.
- Add mock journeys and end-to-end integration tests for short/zero-distance
  drives, missing signals, stale telemetry, mid-drive Loan activation,
  duplicates, reminders, acknowledgement, expiry, retention, and restart.
- Add structured, allow-listed operational logging and a local process health
  check suitable for a container.

Acceptance criteria:

- Normal+off persists no journey history and sends no alerts.
- Normal+on records both transitions and sends no alerts.
- Loan Monitoring persists the journey and sends start/end alerts; an active
  start alert is superseded at drive end.
- A Normal recorded journey promoted mid-drive sends only its end alert, using
  genuine stored start data and a separate Loan activation time.
- Successful unacknowledged alerts repeat at the configured interval.
- Acknowledgement stops subsequent sends; expiry also stops them.
- A restart does not lose state or normally replay processed Telegram updates.
- Known crash-window duplicate delivery is documented and safe to acknowledge.

Suggested commit: `feat: orchestrate durable mock loan monitoring`

### Milestone 6: containers and public CI

**Complexity:** Medium, approximately 4–7 hours.

Planned changes:

- Add a non-root, multi-stage Dockerfile with a small Python 3.12 base and a
  persistent `/data` directory.
- Add Compose service, named volume, health check, `init`, and an appropriate
  restart policy; do not bake secrets into image layers.
- Add GitHub Actions for formatting/linting, type checking, pytest, dependency
  installation, and BuildKit validation for `linux/amd64` and `linux/arm64`.
- Add a secret scanner or equivalent CI check where it is stable and useful.
- Complete macOS, Ubuntu, and OCI ARM64 runbooks without executing an OCI
  deployment.

Acceptance criteria:

- Tests pass on the host and in the container.
- Compose restart preserves the SQLite database.
- Both platform images build successfully (load/run only the native image in
  local tests; validate the other architecture through Buildx).
- Image contains no `.env`, Git metadata, database, test secret, or personal ID.
- Public CI logs/artifacts contain only synthetic journey data and never emit
  coordinates from runtime inputs.

Suggested commit: `build: add portable container and public ci checks`

**Approval checkpoint C:** Review the completed local/container evidence before
any deployment or creation of remote repository settings.

### Milestone 7: release readiness and manual acceptance

**Complexity:** Small–Medium, approximately 3–5 hours plus observation time.

Planned changes:

- Run the full quality gate and inspect container/runtime permissions.
- Perform an explicitly approved manual Telegram test using local private
  environment values, if desired.
- Record test outcomes and known limitations.
- Finalise README quick start, operations, troubleshooting, security, testing,
  and learning documentation.

Acceptance criteria:

- All automated checks pass and their commands/results are reported.
- No secret or personal data appears in Git diff/history or build context.
- Manual scenario, if approved, demonstrates the recording-policy matrix, short
  and missing-data journeys, both transitions, one reminder, acknowledgement,
  and restart recovery.
- Documentation accurately matches source paths and tested behaviour.

Suggested commit: `docs: complete phase one operating and learning guides`

**Approval checkpoint D:** OCI deployment, GitHub remote creation/push, and any
cloud or DNS change remain separate actions requiring explicit permission.

## 4. Planned quality gate

Exact tools will be pinned/configured in `pyproject.toml` after approval. The
proposed gate is:

1. Formatter check.
2. Linter.
3. Static type checker.
4. `pytest` unit and integration suites with branch coverage focused on domain,
   access control, drive state/policy, privacy, retention, and retry paths.
5. Container build for both target platforms.
6. Compose configuration validation and native-architecture smoke test.
7. Secret/personal-data review of tracked files and image context.

The project should optimise for understandable tests rather than chase an
arbitrary coverage percentage. Security decisions, state transitions, expiry,
journey deduplication, missing-data handling, retention, and restart behaviour
require complete behavioural coverage.

## 5. Risks and planned mitigations

| Risk | Impact | Planned mitigation |
|---|---|---|
| Ambiguous expiry expectation | Alerts stop too early/late | Approve a configurable 15-minute default before implementation. |
| Duplicate send at crash boundary | User sees the same alert twice | Durable alert UUID, idempotent ack, at-least-once documentation. |
| Telegram outage/rate limit | Delayed alerts and callbacks | Timeouts, bounded retry, `retry_after`, persistent due time, safe logs. |
| Unauthorised update | State manipulation or information leak | Exact user+chat allow-list before parsing/action; denial tests. |
| Secret/personal data in public Git | Credential or privacy incident | Synthetic fixtures, ignore/build-context rules, CI without real secrets, review gate. |
| Normal personal trip retained accidentally | Unwanted location/history collection | Default personal recording off; strip optional telemetry before persistence; policy tests. |
| Missing telemetry treated as zero/old value | False trip history | Nullable typed fields, freshness-to-`UNKNOWN`, no carry-forward/interpolation. |
| Duplicate or split journey | Misleading history and alerts | Unique event/start keys, one-active-drive constraint, atomic state/drive/alert transaction. |
| Active journey deleted by retention | Permanent incomplete history | Protect in-progress drives/active alerts; bounded UTC cleanup tests. |
| Route storage growth/privacy | Disk use and sensitive trail retention | Disabled by default; separate shorter retention; measure actual SQLite size. |
| SQLite file stored in container layer | State lost on recreation | Required persistent volume and startup path validation. |
| Host clock drift | Wrong expiry/display | Aware UTC only, `zoneinfo`, documented NTP requirement, fake clock tests. |
| ARM64 dependency/image issue | OCI deployment failure | Pure-Python/minimal dependencies and multi-platform build validation. |
| `UNKNOWN` hides real timing | Misleading notification | Retain stable baseline and label time as observed, not exact transition time. |
| Scope growth into future integrations | Learning project becomes brittle | Stable source/channel boundaries; separate phase, ADR, and approval for each integration. |

## 6. Explicitly deferred work

### Product roadmap

1. Finish the mock driving monitor. Local Docker and Compose persistence are
   verified. The next step is to review the GitHub Actions workflow diff, then
   add Python quality checks and builds for `linux/amd64` and `linux/arm64`.
2. Integrate real Tesla data after evaluating Fleet Telemetry and polling.
3. Add monitoring schedules, external health checks, and stale-data alerts.
4. Add isolated, read-only OpenClaw access to approved monitoring data.
5. Integrate Home Assistant as a standalone phase.

Telegram remains the monitoring notification channel. Android, Pixel Watch,
and Google Nest remain in the backlog.

### Phase 2 polling trial

Access-token expiry exposed a monitoring gap during the live trial. The approved
follow-up adds renewable credentials, private persistent token rotation,
authentication status and one durable warning per incident. This is implemented
in the current worktree; independent review, a release, deployment and live
refresh verification remain checkpoints before relying on it on OCI. See
[ADR-0005](decisions/0005-tesla-token-lifecycle.md) and the
[deployment guide](deployment.md#authorise-tesla-credentials-on-the-development-machine).

- Poll Tesla from OCI every 60 seconds after an authorised `/monitor on`.
  Monitoring is off by default and stays enabled across midnight and service
  restarts until `/monitor off`. Avoid wake commands.
  Measure movement-alert latency against a two-minute target. Polling can
  miss brief movement between checks or during an outage.
- Alert on the first fresh reading that confirms movement. Keep the existing
  acknowledgement and reminders for the drive-start alert. A stop in traffic
  leaves the journey open. A fresh Park reading closes it and sends one summary.
- After two consecutive failed or stale polls, send one outage warning based
  on the last reliable state:
  - Parked: say the app cannot get fresh vehicle data and suggest checking
    the Tesla app.
  - Driving: say contact was lost during the drive and include an Acknowledge
    button. Keep the journey open.
- Send no repeat outage warnings while the same outage continues. A fresh
  reading clears the outage. If the car is still driving, continue tracking the
  same journey without another start alert. If it is parked, close the journey
  and send the summary using the observed timestamps.
- Verify both outage cases, recovery to Driving or Park, and a restart during
  an outage. A restart must preserve the open journey and avoid sending a
  duplicate outage warning. Keep the data-source interface open to Fleet
  Telemetry later.

### Outside the current Phase 1 scope

- Real Tesla ingestion, VIN/vehicle ID, OAuth, virtual keys, command signing,
  polling, or Fleet Telemetry. Runtime real journey history begins only in a
  separately approved future integration.
- 10:00–17:00 selected-day scheduling.
- External uptime/stale-telemetry monitoring.
- Android, Pixel Watch, Home Assistant, Google Nest, or OpenClaw access.
- Multiple vehicles, users, service replicas, or a remote database.
- OCI provisioning, firewall/SSH changes, domain/DNS work, or automated deploys.
- Creation, visibility changes, or pushing of a GitHub remote.
