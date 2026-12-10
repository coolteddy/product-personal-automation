# Deployment Design

## Current status and boundary

Release `v0.1.1` was deployed manually and smoke-tested on OCI ARM64 with
mock vehicle data. Automated deployment remains planned.

## Portability target

One OCI-compatible image and Compose model will support:

- macOS development through Docker Desktop (host may be Apple Silicon or Intel);
- Dell Ubuntu development on `linux/amd64`; and
- the existing OCI ARM64 VM on `linux/arm64`.

The Python 3.12+ service uses standard-library SQLite, timezone support and synchronous HTTPS via `urllib.request`.

## Proposed container

The Dockerfile will use a pinned Python 3.12 slim base by digest or a documented
update process, a multi-stage build where useful, and these controls:

- non-root runtime user with no login shell;
- application code read-only at runtime;
- only `/data` writable for SQLite and its WAL/SHM files;
- no `.env`, database, Git directory, tests, caches, or credentials copied into
  the image;
- an exec-form entrypoint so signals reach Python;
- a health check that tests process/application liveness without exposing a
  network port or claiming that mock telemetry is fresh; and
- OCI labels for source/revision after a public remote exists.

The image must not embed secrets through `ARG`, `ENV`, layers, labels, or build
logs.

## Proposed Compose service

Compose will define one service and one named persistent volume. The intended
operational settings are:

- `restart: unless-stopped` for personal-host resilience;
- `init: true` for signal and child-process handling;
- a read-only root filesystem if dependency/runtime behaviour permits it;
- a writable mounted `/data` volume;
- environment values supplied at runtime from an ignored local file or host
  secret mechanism;
- no published ports because Telegram long polling is outbound;
- conservative log rotation; and
- a stop grace period long enough to finish short SQLite transactions.

The database path inside the container will be stable, for example
`/data/personal_automation.sqlite3`. Deleting/recreating the container must not
delete the volume.

## Configuration contract

The final `.env.example` will document names with synthetic placeholders only.
Proposed settings include:

| Setting | Purpose | Public example policy |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | Authenticates Bot API calls | obvious non-working placeholder |
| `TELEGRAM_AUTHORIZED_USER_ID` | Exact allowed Telegram user | synthetic integer |
| `TELEGRAM_AUTHORIZED_CHAT_ID` | Exact allowed chat | synthetic integer |
| `DATABASE_PATH` | SQLite location | safe local/container path |
| `TELEMETRY_STALE_SECONDS` | Freshness threshold | `120` |
| `DRIVE_RETENTION_DAYS` | Completed journey retention | `90` |
| `ROUTE_RETENTION_DAYS` | Route-point retention | `30` |
| `RECORD_ROUTE_POINTS` | Collect route points | `off` |

The current worker uses a 60-second reminder interval and 15-minute alert expiry.

## Platform notes

### macOS

Local development can use a Python virtual environment for fast feedback and
Docker Desktop for parity. SQLite data in Compose stays in a named volume. File
ownership differs between Docker Desktop's VM and native Linux, so the design
avoids assuming host UID equivalence.

### Ubuntu

Native Python development and Docker Engine are both supported. The operator
must grant the runtime user access only to the chosen project/data directory.
The deployment should not require privileged containers or host networking.

### OCI ARM64

For the manual deployment, use `compose.release.yaml` and a private `.env`
with the Telegram settings and `AUTOMATION_IMAGE_TAG=v0.1.1`.
Run these commands from the OCI checkout:

```sh
sudo docker compose -f compose.release.yaml config --images
sudo docker compose -f compose.release.yaml pull
sudo docker compose -f compose.release.yaml up -d --pull never
sudo docker compose -f compose.release.yaml ps
```

`config --images` shows the selected image. `pull` downloads it, and `up -d`
starts it in the background. `--pull never` uses the image just downloaded.
If another machine uses the same Telegram token, stop that instance after
the pull and before `up` so only one instance polls Telegram.

The OCI smoke test verified `/status`, a Loan Mode start and end alert, a
reminder about a minute later, and acknowledgement from the reminder.
On a fresh database, send `/mock parked` before `/mock driving` to establish
the parked baseline. After the test, send `/mode normal`.

To stop the service while keeping SQLite, run
`sudo docker compose -f compose.release.yaml stop automation`. For an image
rollback, choose the previous tag in `.env`, then repeat the pull and start
commands under the same Compose project. Check database compatibility before
rolling back across a schema change.

Deployment is an approval-gated manual action after multi-platform validation.
The expected topology is one Compose service on the existing ARM64 VM with only
outbound HTTPS and DNS needed for Telegram. No application inbound port, public
load balancer, or webhook is required.

Before an approved deployment, the operator should separately verify:

- host OS updates, time synchronisation, disk capacity, and Docker/Compose
  versions;
- restrictive SSH and OCI network rules under the operator's existing policy;
- private placement and permissions of runtime environment and database files;
- volume backup location, encryption, retention, and restore test; and
- outbound access to Telegram without logging the bot URL/token.

This project will not automate OCI networking, IAM, instance changes, or Docker
installation without another explicit scope and approval.

## Backup and restore design

The SQLite database contains alert history and Telegram metadata and must be
treated as private. Copying a live WAL database as arbitrary files can produce
an inconsistent backup. The final runbook will use SQLite's supported online
backup mechanism or a controlled application stop/checkpoint, then protect the
result with restrictive permissions and encryption appropriate to the host.

A restore test must verify schema version, integrity, active alerts, stable
vehicle state, and update offset before starting the service. Backups must never
be committed or uploaded as public CI artifacts.

## Upgrade and rollback design

Before replacing an image:

1. Review release notes and migration compatibility.
2. Create and verify a private database backup.
3. Pull/build the exact image revision for the host architecture.
4. Stop the single service cleanly and start the new revision.
5. Check migration/startup logs, health, and a mock state/status workflow.

Schema migrations will be forward-only in normal operation. Application rollback
across an incompatible migration requires restoring the matching backup; the
service must refuse an unknown newer schema instead of guessing.

## Authorise Tesla credentials on the development machine

Run the reusable helper in the repository on your Mac, where browser consent
is available:

```sh
python3 scripts/tesla-authorize.py --save-env .env
```

The helper uses the already registered `http://localhost:8765/callback` URL.
After consent, the browser may show a connection error because no local server
is running. Copy the complete callback URL into the helper's hidden prompt.
Do not paste it into chat. This helper stores the VIN, client ID, access token,
refresh token and UTC expiry in the existing private `.env` file with mode 0600.
It preserves other settings, does not save the client secret, and makes no
vehicle request. The domain registration and public key do not change.

The updated application renews access using `TESLA_CLIENT_ID`,
`TESLA_REFRESH_TOKEN` and `TESLA_TOKEN_EXPIRES_AT`; supply all three together.
This feature must be released and deployed before relying on it: the previously
deployed v0.2.1 image does not refresh tokens. Updating `.env` requires recreating the container for its environment
to change; a plain container restart retains the old environment. Transfer
credentials privately over SSH and preserve OCI-specific settings such as the
release image tag. Review the transfer and recreation commands before deployment.

Tesla's [token documentation](https://developer.tesla.com/docs/fleet-api/authentication/third-party-tokens)
requires `offline_access` for a refresh token and saving the replacement refresh
token after renewal. Renewal runs only while monitoring is on. The worker
refreshes within one minute of expiry; enabling monitoring with expired access
also triggers renewal. Temporary refresh failures pause vehicle reads and retry
after at least 60 seconds, subject to numeric `Retry-After` up to one day.

Rotated tokens are saved as mode 0600 in `tesla-tokens.json` beside the configured
database (`/data/tesla-tokens.json` in Compose), on the existing persistent volume.
The container user must be able to write that directory. Do not print or commit
the file. It is plaintext credential storage: protect the host, volume and backups.
One worker owns the refresh token; keep the Mac bot stopped while OCI uses it.

The original `.env` bootstraps this store. On restart, unchanged bootstrap values
reuse the rotated tokens. Deliberately changing the bootstrap authorisation
values replaces saved credentials on the next enabled poll. Do not casually edit
these values or restore an old token-file backup: it may contain consumed refresh
tokens. A rejected refresh grant is remembered across restarts; reauthorise with
the helper, privately update OCI's env settings, and recreate the container.

If the token file is lost entirely, the app falls back to the `.env` bootstrap.
After token rotation that bootstrap refresh token may already be consumed. If
Tesla rejects it, fresh browser authorisation is needed; recreating the container
with the same stale env values cannot restore access.

`/status` distinguishes enabled polling from authentication health and fresh
vehicle data. An authentication problem queues one durable Telegram warning,
even without a known parked/driving state. If Telegram is unavailable, delivery
retries continue after `/monitor off`. A successful authenticated vehicle response
clears the incident. If an already notified temporary renewal failure becomes
an action-required login failure, one follow-up asks you to renew authorisation.
The persistent escalation marker prevents further follow-ups during that incident,
including after restarts or intermediate failure-state changes. Failed Telegram
delivery still retries. Open drives stay open until fresh Park data arrives.

If credential storage is damaged or unwritable, inspect permissions without
printing its contents and correct the storage problem. For an irrecoverably
damaged token file, stop the service, obtain new authorisation, privately replace
the bootstrap settings and remove the damaged credential file only after approval.
An interrupted rotation between Tesla's response and disk persistence may also
require fresh authorisation. Normal application rollback to v0.2.1 loses automatic
refresh; it cannot use the newer tokens stored in this file.

## Observability and limitations

Container running/healthy does not prove that Telegram delivery succeeds or
that future Tesla telemetry is fresh. Phase 1 relies on structured logs and a
local health signal. External monitoring and stale-telemetry alerts are future
work and must be independent of the service they monitor.
