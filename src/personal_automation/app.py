"""Run the mock observation, Telegram and history workflows."""

import logging
import re
from datetime import UTC, datetime, timedelta
from time import sleep
from typing import Any

from .alerting import dispatch_authentication, dispatch_once, dispatch_warning
from .config import Settings
from .database import SQLiteStore
from .domain import OperationalMode, VehicleState
from .mock_source import mock_sample
from .polling import poll_once
from .telegram import TelegramClient, TelegramError
from .tesla_auth import TeslaTokenManager
from .vehicle_source import TeslaPollingSource

LOG = logging.getLogger(__name__)


def utc_now() -> datetime:
    """Return the current time in UTC."""
    return datetime.now(UTC)


def reply(client: TelegramClient, method: str, **payload: Any) -> None:
    """Attempt a Telegram response without undoing a committed action."""
    try:
        client.call(method, **payload)
    except TelegramError:
        LOG.warning("Telegram response failed")


def allowed(item: dict, message: dict, settings: Settings) -> bool:
    """Require both configured Telegram identities."""
    sender = item.get("from")
    chat = message.get("chat")
    return (isinstance(sender, dict) and isinstance(chat, dict)
            and sender.get("id") == settings.user_id and chat.get("id") == settings.chat_id)


def handle_update(update: dict, store: SQLiteStore, client: TelegramClient,
                  settings: Settings, now: datetime) -> None:
    """Apply an authorised command or acknowledgement."""
    callback = update.get("callback_query")
    if isinstance(callback, dict):
        message = callback.get("message")
        response = "Unavailable"
        data = callback.get("data")
        if (
            isinstance(message, dict)
            and allowed(callback, message, settings)
            and isinstance(data, str)
        ):
            if re.fullmatch(r"ack:v1:[0-9a-f]{32}", data):
                response = store.acknowledge(data.removeprefix("ack:v1:"), now).capitalize()
            elif re.fullmatch(r"outage:v1:[0-9a-f]{32}", data):
                response = store.acknowledge_warning(data.removeprefix("outage:v1:")).capitalize()
        if isinstance(callback.get("id"), str):
            reply(client, "answerCallbackQuery", callback_query_id=callback["id"], text=response)
        return
    message = update.get("message")
    if not isinstance(message, dict) or not allowed(message, message, settings):
        return
    body = message.get("text")
    if not isinstance(body, str):
        return
    words = body.lower().split()
    update_id = update.get("update_id")
    if type(update_id) is not int:
        return
    event_id = f"telegram:{update_id}"
    if words == ["/status"]:
        state = store.status()
        latest = state["latest"] or VehicleState.UNKNOWN
        if state["observed_at"] and now - datetime.fromisoformat(state["observed_at"]) >= store.stale_after:
            latest = VehicleState.UNKNOWN
        recording = "on" if state["recording"] else "off"
        response = f"Mode: {state['mode']}\nPersonal recording: {recording}\nState: {latest}"
        if settings.tesla_token:
            active = store.monitoring_enabled()
            response += f"\nTesla polling: {'on' if active else 'off'}"
            authentication = store.authentication_status()["status"]
            descriptions = {"unchecked": "not checked", "ok": "last request accepted",
                            "action_required": "action required", "retrying": "renewal retry pending",
                            "storage_error": "credential storage unavailable"}
            response += f"\nTesla authentication: {descriptions[authentication]}"
            fresh = latest != VehicleState.UNKNOWN
            response += f"\nFresh vehicle data: {'available' if active and fresh else 'unavailable'}"
    elif words in (["/monitor", "on"], ["/monitor", "off"]):
        if not settings.tesla_token:
            response = "Tesla polling is not configured."
        else:
            enabled = words[1] == "on"
            store.set_monitoring(enabled, event_id, now)
            response = "Tesla polling enabled." if enabled else "Tesla polling stopped."
    elif words in (["/mode", "normal"], ["/mode", "loan"]):
        mode = OperationalMode.NORMAL if words[1] == "normal" else OperationalMode.LOAN_MONITORING
        response = store.set_preferences(now, mode=mode, event_id=event_id)
    elif words in (["/recording", "on"], ["/recording", "off"]):
        response = store.set_preferences(now, recording=words[1] == "on", event_id=event_id)
    elif len(words) == 2 and words[0] == "/mock":
        if settings.tesla_token:
            reply(client, "sendMessage", chat_id=settings.chat_id, text="Mock commands are disabled in Tesla mode.")
            return
        try:
            mock_state = VehicleState(words[1].upper())
        except ValueError:
            response = "Use /mock parked, driving, or unknown."
        else:
            store.process(mock_sample(event_id, now, mock_state), now)
            response = f"Mock state: {mock_state}"
    elif words == ["/help"]:
        response = "/mock parked|driving|unknown\n/mode normal|loan\n/recording on|off\n/status"
        if settings.tesla_token:
            response = "/monitor on|off\n/status"
    else:
        return
    reply(client, "sendMessage", chat_id=settings.chat_id, text=response)


def run(settings: Settings) -> None:
    """Run one worker and interleave polling, dispatch and retention."""
    store = SQLiteStore(settings.database, stale_seconds=settings.stale_seconds,
                        route_points=settings.route_points)
    client = TelegramClient(settings.token)
    source = None
    if settings.tesla_token:
        auth = TeslaTokenManager(settings.database.with_name("tesla-tokens.json"), settings.tesla_vin,
                                 settings.tesla_client_id, settings.tesla_token,
                                 settings.tesla_refresh_token, settings.tesla_expires_at)
        source = TeslaPollingSource(settings.tesla_vin, settings.tesla_token, auth)
    next_vehicle_poll = utc_now()
    offset = store.status()["telegram_offset"]
    next_cleanup = utc_now()
    poll_after = next_cleanup
    while True:
        now = utc_now()
        if source and now >= next_vehicle_poll and store.monitoring_enabled():
            poll_once(source, store, utc_now)
            next_vehicle_poll = now + timedelta(seconds=60)
        if source:
            dispatch_authentication(store, client, settings.chat_id, utc_now)
            dispatch_warning(store, client, settings.chat_id, utc_now)
        dispatch_once(store, client, settings.chat_id, utc_now)
        if now >= next_cleanup:
            store.purge(now, settings.summary_days, settings.route_days)
            next_cleanup = now + timedelta(days=1)
        if now < poll_after:
            sleep(1)
            continue
        try:
            updates = client.call("getUpdates", offset=offset, timeout=1, limit=10,
                                  allowed_updates=["message", "callback_query"])
        except TelegramError as error:
            LOG.warning("Telegram polling failed")
            poll_after = utc_now() + timedelta(seconds=max(5, error.retry_after))
            continue
        for update in updates:
            handle_update(update, store, client, settings, utc_now())
            offset = update["update_id"] + 1
            store.set_offset(offset)
