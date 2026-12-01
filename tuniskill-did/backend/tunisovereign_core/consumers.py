"""Django Channels WebSocket: ws://<host>/ws/live/?token=<JWT access token> streams live platform events."""
from urllib.parse import parse_qs

from channels.generic.websocket import AsyncJsonWebsocketConsumer
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import AccessToken

from .notifications import LIVE_GROUP


class LiveFeedConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        token = parse_qs(self.scope["query_string"].decode()).get("token", [""])[0]
        try:
            AccessToken(token)
        except TokenError:
            await self.close(code=4401)
            return
        await self.channel_layer.group_add(LIVE_GROUP, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        await self.channel_layer.group_discard(LIVE_GROUP, self.channel_name)

    async def live_event(self, message):  # handles {"type": "live.event", ...}
        await self.send_json({"event": message["event"], "payload": message["payload"]})
