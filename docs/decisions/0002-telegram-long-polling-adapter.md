# ADR-0002: Direct Telegram Bot API adapter with long polling

- Status: Accepted
- Date: 2026-11-23

## Context

The service must send messages with inline callbacks and receive authorised mock
commands/acknowledgements. Minimal dependencies, no inbound public endpoint, and
clear learning value are priorities.

## Decision

Use a synchronous adapter over the Telegram Bot API via `urllib.request`. The worker long-polls outbound and stores its cursor in SQLite. Tests substitute a fake client. A slow request can delay other work in the same loop.

## Consequences

- No webhook, TLS certificate, inbound port, DNS, or reverse proxy is required.
- Bot API payloads, errors, rate limits, offset handling, and token redaction are
  application responsibilities and require contract tests.
- The adapter remains small and exposes the mechanics valuable for Python
  learning.
- A mature framework may become preferable if command/channel scope expands; a
  later ADR can replace this decision.

## Alternatives considered

- Telegram framework: convenient and mature but adds dependency surface and
  hides behaviour that is small enough for Phase 1.
- Webhook: lower update latency at scale but creates an unnecessary public
  ingress/security/operations boundary for one personal bot.
- Asynchronous HTTP: could isolate network delays but adds concurrency to the worker.
