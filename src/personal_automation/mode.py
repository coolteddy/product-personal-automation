"""Recording and notification decisions for new drives."""

from .domain import NotificationPolicy, OperationalMode


def recording_policy(mode: OperationalMode, personal_recording: bool) -> tuple[bool, NotificationPolicy]:
    """Return whether to record and which notification policy to use."""
    if mode == OperationalMode.LOAN_MONITORING:
        return True, NotificationPolicy.START_AND_END_WITH_ACK
    return personal_recording, NotificationPolicy.NONE
