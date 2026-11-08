"""Real-time fan-out over Django Channels.

Every location update / trip event is published to two groups:

* ``org.<id>``   – college admins watching the live map
* ``route.<id>`` – students whose assigned route the trip runs on

So a student only ever receives updates for their own route, and one
college never sees another college's buses.
"""

import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

logger = logging.getLogger(__name__)

# Event types sent to WebSocket clients.
BUS_LOCATION = "bus_location"
TRIP_STARTED = "trip_started"
TRIP_ENDED = "trip_ended"
ISSUE_REPORTED = "issue_reported"
ISSUE_RESOLVED = "issue_resolved"


def org_group(org_id):
    return f"org.{org_id}"


def route_group(route_id):
    return f"route.{route_id}"


def trip_live_payload(trip, public=False):
    """Serialisable view of a trip for maps.

    ``public=True`` is the student-facing version: it never exposes a
    driver's login id (shown only as their real name, if set).
    """
    driver = trip.driver
    if driver is None:
        driver_name = ""
    elif public:
        driver_name = driver.get_full_name()
    else:
        driver_name = driver.get_full_name() or driver.username
    return {
        "trip_id": trip.id,
        "status": trip.status,
        "bus": trip.bus.registration_no if trip.bus_id else "",
        "bus_name": trip.bus.name if trip.bus_id else "",
        "route": trip.route.name if trip.route_id else "",
        "route_id": trip.route_id,
        "driver": driver_name,
        "lat": trip.last_lat,
        "lon": trip.last_lon,
        "speed": trip.last_speed,
        "heading": trip.last_heading,
        "updated_at": trip.last_ping_at.isoformat() if trip.last_ping_at else None,
        "started_at": trip.start_time.isoformat() if trip.start_time else None,
        "has_issue": trip.has_issue,
        "issue_text": trip.issue_text or "",
    }


def _send(messages):
    layer = get_channel_layer()
    if layer is None:
        return
    for group, message in messages:
        try:
            async_to_sync(layer.group_send)(group, {"type": "live.event", "payload": message})
        except Exception:  # never let a broker hiccup fail a driver's request
            logger.exception("Failed to publish %s to %s", message.get("type"), group)


def broadcast_trip_event(trip, event_type):
    """Publish a trip event after the current DB transaction commits."""
    messages = [(org_group(trip.organization_id), {"type": event_type, **trip_live_payload(trip)})]
    if trip.route_id:
        messages.append((route_group(trip.route_id), {"type": event_type, **trip_live_payload(trip, public=True)}))
    transaction.on_commit(lambda: _send(messages))
