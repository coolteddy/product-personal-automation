# ADR-0001: Modular monolith with SQLite

- Status: Accepted
- Date: 2026-11-23

## Context

Phase 1 serves one personal workflow on one small OCI VM. It needs durable state
and restart recovery but not horizontal scale. The project should teach clear
Python boundaries without imposing distributed-system operations.

## Decision

Build one Python process as a modular monolith and use one local SQLite database
on a persistent volume. Separate domain, persistence, Telegram, scheduling, and
mock-source responsibilities through modules and injected interfaces. Support
exactly one service replica and one writer in Phase 1.

## Consequences

- Local development, backup, deployment, and ARM64 portability stay simple.
- Atomic transition-and-alert writes need no external database or broker.
- Modules remain independently testable and adapters can be replaced later.
- SQLite volume protection and correct backups are operational requirements.
- Horizontal replicas/high availability are unsupported; future scale would need
  leasing and a shared database/queue, justified by a new ADR.

## Alternatives considered

- PostgreSQL: robust for concurrency, but unnecessary infrastructure and
  credential/backup overhead for one Phase 1 process.
- Separate ingestion/notification services plus a queue: stronger isolation at
  much greater learning and operational complexity without a current need.
- In-memory/file-only state: cannot meet durable acknowledgement and restart
  requirements reliably.
