# ADR-0004: At-least-once notification delivery

- Status: Accepted
- Date: 2026-11-23

## Context

Creating an alert in SQLite and sending it through Telegram span two systems
without a shared transaction. Telegram message sending does not provide this
design with a durable idempotency key tied atomically to SQLite.

## Decision

Commit an alert before sending it. After Telegram accepts a message, record the
delivery result and next due time. On uncertain outcome or process restart,
retry the same durable alert. Use the same opaque alert UUID/callback for every
delivery and make acknowledgement idempotent.

## Consequences

- A committed alert is not silently lost because a process stops before send.
- If Telegram accepts the message and the process dies before recording success,
  the user may receive a duplicate after restart.
- Any duplicate refers to the same alert, and acknowledging any delivery stops
  future reminders.
- Documentation and tests must state at-least-once, not exactly-once, semantics.

## Alternatives considered

- Record success before send: avoids duplicates but can permanently lose an
  alert if the process stops before Telegram accepts it.
- Best-effort in-memory delivery: fails persistence/restart requirements.
- Distributed transaction/external message broker: Telegram still cannot join
  the transaction; complexity would not create true exactly-once delivery.
