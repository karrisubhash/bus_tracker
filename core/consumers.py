"""from channels.generic.websocket import AsyncWebsocketConsumer
import json

class BusLocationConsumer(AsyncWebsocketConsumer):

    async def connect(self):
        await self.channel_layer.group_add(
            "bus_locations",
            self.channel_name
        )
        await self.accept()

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(
            "bus_locations",
            self.channel_name
        )

    async def bus_location(self, event):
        await self.send(text_data=json.dumps(event["data"]))
"""
from channels.generic.websocket import AsyncWebsocketConsumer
import json

class BusLocationConsumer(AsyncWebsocketConsumer):

    async def connect(self):
        await self.channel_layer.group_add(
            "bus_locations",
            self.channel_name
        )
        await self.accept()

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(
            "bus_locations",
            self.channel_name
        )

    async def bus_location(self, event):
        # "trip ended" messages only carry trip_id + ended, so read every field safely.
        await self.send(text_data=json.dumps({
            "trip_id": event.get("trip_id"),
            "lat": event.get("lat"),
            "lon": event.get("lon"),
            "bus": event.get("bus", ""),
            "driver": event.get("driver", ""),
            "route": event.get("route", ""),
            "has_issue": event.get("has_issue", False),
            "ended": event.get("ended", False),
        }))
