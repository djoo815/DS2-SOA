"""Outbound events: live WebSocket feed (Django Channels) and n8n boundary webhook."""
import logging

import requests
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings

LIVE_GROUP = "tuniskill_live"
log = logging.getLogger(__name__)


def broadcast(event: str, payload: dict):
    async_to_sync(get_channel_layer().group_send)(
        LIVE_GROUP, {"type": "live.event", "event": event, "payload": payload}
    )


def notify_n8n(event: str, payload: dict):
    """Fire-and-forget: an n8n outage must never break the core pipeline."""
    if not settings.N8N_WEBHOOK_URL:
        return
    try:
        requests.post(settings.N8N_WEBHOOK_URL, json={"event": event, **payload}, timeout=3)
    except requests.RequestException as exc:
        log.warning("n8n webhook failed for %s: %s", event, exc)
