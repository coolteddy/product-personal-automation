# Architecture Decision Records

Architecture Decision Records (ADRs) capture significant choices and their
trade-offs. Status `Accepted` identifies the decisions in use in the mock Python service.

- [ADR-0001: Modular monolith with SQLite](0001-modular-monolith-and-sqlite.md)
- [ADR-0002: Direct Telegram Bot API adapter with long polling](0002-telegram-long-polling-adapter.md)
- [ADR-0003: Stable-state handling for UNKNOWN observations](0003-unknown-state-semantics.md)
- [ADR-0004: At-least-once notification delivery](0004-at-least-once-alert-delivery.md)
- [ADR-0005: Single-worker Tesla token lifecycle](0005-tesla-token-lifecycle.md)

New integrations or a reversal of these trade-offs should add/supersede an ADR
rather than silently editing historical rationale.
