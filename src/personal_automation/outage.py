"""Decide when a polling outage should trigger a warning."""

from .domain import VehicleState


def warning_after_failed_poll(
    last_reliable_state: VehicleState | None,
    consecutive_failures: int,
) -> VehicleState | None:
    """Choose a warning after a failed poll. Fresh polls reset the count separately."""
    if consecutive_failures != 2:
        return None
    if last_reliable_state in (VehicleState.PARKED, VehicleState.DRIVING):
        return last_reliable_state
    return None
