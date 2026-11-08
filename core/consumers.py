from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from .models import Trip, User
from .realtime import org_group, route_group, trip_live_payload

CLOSE_UNAUTHENTICATED = 4401
CLOSE_FORBIDDEN = 4403


class LiveConsumer(AsyncJsonWebsocketConsumer):
    """Live bus positions.

    * College admins receive every bus of their organization.
    * Students receive only buses running on their assigned route.

    Auth: session cookie (web pages) or ``?token=<JWT access token>`` (apps).
    On connect the client receives ``{"type": "snapshot", "buses": [...]}``
    followed by incremental events (see core.realtime).
    """

    groups_joined = ()

    async def connect(self):
        user = self.scope.get("user")
        if user is None or not user.is_authenticated:
            await self.accept()
            await self.close(code=CLOSE_UNAUTHENTICATED)
            return
        resolved = await self._resolve(user.pk)
        if resolved is None:
            await self.accept()
            await self.close(code=CLOSE_FORBIDDEN)
            return
        groups, snapshot = resolved
        for group in groups:
            await self.channel_layer.group_add(group, self.channel_name)
        self.groups_joined = groups
        await self.accept()
        await self.send_json({"type": "snapshot", "buses": snapshot})

    @database_sync_to_async
    def _resolve(self, user_id):
        user = User.objects.select_related("organization").filter(pk=user_id, is_active=True).first()
        if user is None or user.organization is None or not user.organization.is_active:
            return None
        trips = Trip.objects.select_related("bus", "route", "driver").filter(
            organization_id=user.organization_id, status=Trip.Status.ONGOING
        )
        if user.role == User.Role.ADMIN:
            groups = [org_group(user.organization_id)]
        elif user.role == User.Role.STUDENT:
            if not user.route_id:
                return [], []
            groups = [route_group(user.route_id)]
            trips = trips.filter(route_id=user.route_id)
        else:
            return None
        public = user.role == User.Role.STUDENT
        return groups, [trip_live_payload(t, public=public) for t in trips]

    async def disconnect(self, code):
        for group in self.groups_joined:
            await self.channel_layer.group_discard(group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        if isinstance(content, dict) and content.get("type") == "ping":
            await self.send_json({"type": "pong"})

    async def live_event(self, event):
        await self.send_json(event["payload"])
