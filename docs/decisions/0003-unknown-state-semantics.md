# ADR-0003: Stable-state handling for UNKNOWN observations

- Status: Accepted
- Date: 2026-11-23

## Context

`UNKNOWN` represents missing or unusable telemetry rather than a physical motion
state. If it replaces the transition baseline, `PARKED -> UNKNOWN -> DRIVING`
would lose a useful notification. If ignored entirely, operators cannot see the
latest raw observation or reason about gaps.

## Decision

Persist both the latest raw observed state and the latest stable state
(`PARKED`/`DRIVING`). `UNKNOWN` updates the raw observation and time but leaves
the stable baseline unchanged. The next stable observation is compared with the
last stable state. The first stable observation after startup establishes the
baseline without an alert.

## Consequences

- Short unknown periods do not suppress the next meaningful transition.
- Raw history still records telemetry gaps.
- A transition detected after a gap is known only to have been observed at that
  time; it may have happened earlier. Message wording and documentation must not
  claim an exact physical transition time.
- A future stale-telemetry alert is separate from driving-state alerts.

## Alternatives considered

- Treat `UNKNOWN` as a full state: produces noisy unknown transitions and loses
  the last meaningful baseline.
- Drop unknown observations: simpler but conceals source quality and makes
  diagnostics weaker.
- Alert immediately on unknown: potentially useful in a future health-monitoring
  phase, but outside Phase 1 driving alerts.
