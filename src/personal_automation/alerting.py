"""Format and deliver pending alerts with durable scheduling."""

import json
from datetime import timedelta

from .database import SQLiteStore
from .drive_history import london_time
from .telegram import TelegramClient, TelegramError


def format_alert(alert: dict) -> str:
    """Build a London-time notification containing only summary measurements."""
    if alert["kind"] == "START":
        return f"Loan monitoring: drive detected\nObserved start: {london_time(alert['started'])}"
    start = json.loads(alert["start_data"] or "{}").get("battery_percent")
    end = json.loads(alert["end_data"] or "{}").get("battery_percent")
    lines = ["Loan monitoring: drive ended", f"Observed start: {london_time(alert['started'])}",
             f"Observed end: {london_time(alert['ended'])}"]
    if alert["loan_started"] != alert["started"]:
        lines.append(f"Loan monitoring enabled: {london_time(alert['loan_started'])}")
    duration = alert["duration_seconds"]
    distance = alert["distance_km"]
    lines.extend([
        "Observed duration: " + ("unavailable" if duration is None else f"{duration:g} seconds"),
        "Distance: " + ("unavailable" if distance is None else f"{distance:g} km"),
        f"Battery: {battery_text(start)} → {battery_text(end)}",
    ])
    return "\n".join(lines)


def battery_text(value: float | None) -> str:
    """Render a battery reading or explicitly mark it unavailable."""
    return "unavailable" if value is None else f"{value:g}%"


def dispatch_once(store: SQLiteStore, client: TelegramClient, chat_id: int, clock) -> None:
    """Send one due alert and update the next deadline with an injected clock."""
    alerts = store.due(clock())
    if not alerts:
        return
    alert = alerts[0]
    try:
        payload = {}
        if alert["kind"] != "LIVE_END":
            payload["reply_markup"] = {"inline_keyboard": [[{"text": "Acknowledge",
                "callback_data": f"ack:v1:{alert['id']}"}]]}
        result = client.call("sendMessage", chat_id=chat_id, text=format_alert(alert), **payload)
    except TelegramError as error:
        failures = alert["failures"] + 1
        delay = max(min(60, 5 * 2 ** min(failures - 1, 4)), error.retry_after)
        store.delivery(alert["id"], clock() + timedelta(seconds=delay), failures, None)
        return
    store.delivery(alert["id"], clock() + timedelta(seconds=60), 0, result["message_id"])


def dispatch_warning(store: SQLiteStore, client: TelegramClient, chat_id: int, clock) -> None:
    """Deliver one outage warning without scheduling acknowledgement reminders."""
    warning = store.due_warning(clock())
    if warning is None:
        return
    payload = {}
    if warning["state"] == "DRIVING":
        text = "Lost contact during a drive. The journey stays open."
        payload["reply_markup"] = {"inline_keyboard": [[{"text": "Acknowledge",
            "callback_data": f"outage:v1:{warning['id']}"}]]}
    else:
        text = "Vehicle status unavailable. Last seen parked. Check the Tesla app."
    try:
        client.call("sendMessage", chat_id=chat_id, text=text, **payload)
    except TelegramError as error:
        store.update_warning(warning["id"], clock() + timedelta(seconds=max(60, error.retry_after)), False)
    else:
        store.update_warning(warning["id"], clock(), True)


def dispatch_authentication(store: SQLiteStore, client: TelegramClient, chat_id: int, clock) -> None:
    """Send one durable authentication warning, including after monitoring is stopped."""
    warning = store.authentication_status()
    if warning["sent"] or warning["due"] is None or warning["due"] > clock().isoformat():
        return
    messages = {
        "action_required": "Tesla authentication failed. Monitoring cannot receive fresh vehicle data. "
                           "Renew Tesla authorisation to restore access.",
        "retrying": "Tesla token renewal is temporarily unavailable. Monitoring cannot receive fresh "
                    "vehicle data. The app will retry automatically.",
        "storage_error": "Tesla credential storage is unavailable. Monitoring cannot receive fresh "
                         "vehicle data. Check the private token file and storage permissions.",
    }
    text = messages.get(warning["status"])
    if text is None:
        return
    try:
        client.call("sendMessage", chat_id=chat_id, text=text)
    except TelegramError as error:
        store.authentication_delivery(clock() + timedelta(seconds=max(60, error.retry_after)), False)
    else:
        store.authentication_delivery(clock(), True)
