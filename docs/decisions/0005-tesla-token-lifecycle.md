# ADR-0005: Single-worker Tesla token lifecycle

Status: Accepted

## Context

A static access token expired while manual monitoring was enabled. The bot
continued reporting polling on but could not obtain fresh driving data. The
single synchronous worker needs renewable credentials and visible auth health.

## Decision

Request `offline_access` during initial browser authorisation. Supply the client
ID, both tokens and aware UTC expiry privately. Refresh within 60 seconds of
expiry only during enabled monitoring, and retry a vehicle HTTP 401 once after
renewal. Retain support for access-only setups with explicit failure reporting.

Store both rotated tokens together in a mode-0600 file beside the database,
written through a flushed/fsynced temporary file and atomic rename. Compare an
env-bootstrap fingerprint to reuse newer rotations after restart, while allowing
deliberate reseeding from a new authorisation. Reject damaged storage rather
than silently replacing it with potentially consumed tokens. Keep newly rotated
credentials in memory if persistence fails, and retry persistence before use.

Persist rejected grants so a restart does not repeatedly submit them. Temporary
refresh failures retry after at least a minute, respecting numeric Retry-After
up to one day. The current conservative behavior pauses vehicle requests during
refresh failure even if the previous access token has a little lifetime left.

Persist a safe authentication status and warning-delivery state in a separate
SQLite table. Queue one warning per incident regardless of known vehicle state;
retry Telegram delivery after monitoring stops. Successful authenticated vehicle
responses clear the incident. No authentication failure closes an open journey.
Allow one follow-up when a temporary renewal failure escalates to a permanent
action-required login failure. Persist an escalation marker until recovery so
restarts or intermediate failure-state changes cannot repeatedly notify it.

## Consequences

The token manager is specific to Tesla polling; a future telemetry adapter can
retain the normalised sample boundary. No dependency or additional service is
introduced. The client secret is not needed for refresh and is not saved.

One worker must own token rotation. Local `.env` bootstrap values become stale
after renewal; they must not override saved rotations on restart. A manual env
change deliberately reseeds the token file. The file and its backups are secrets.
Losing the file falls back to bootstrap credentials; if their refresh token was
already consumed, fresh browser authorisation is required.

The remote refresh and local save are not one transaction. Process/host failure
between them may require reauthorisation. Atomic rename limits partial-file
failure; it is not a guarantee against host or disk loss. Telegram delivery is
also at least once, so a crash between send and commit can duplicate a warning.

Browser consent, real refresh behavior and live vehicle detection need explicit
live verification after release. Offline tests use only invented credentials.
