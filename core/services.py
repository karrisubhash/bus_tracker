"""Trip & tracking business logic.

Kept out of the views so the REST API, the Django admin and management
commands (stale-trip cleanup, demo simulator) all share the same rules.
"""

import math
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from . import realtime
from .geo import haversine_m, simplify_track
from .models import Bus, LocationPing, Route, Trip, User

# A single ping implying a speed above this is treated as a GPS glitch.
MAX_PLAUSIBLE_SPEED_MPS = 70.0  # ~250 km/h
GLITCH_WINDOW_SECONDS = 120


class TripError(Exception):
    """A business-rule violation that maps cleanly onto an HTTP error."""

    def __init__(self, message, status_code=400, code="invalid"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


def _lock_trip(trip_id):
    return (
        Trip.objects.select_for_update(of=("self",))
        .select_related("bus", "route", "driver", "organization")
        .get(pk=trip_id)
    )


def _finish(trip, now):
    trip.status = Trip.Status.COMPLETED
    trip.end_time = now
    trip.save(update_fields=["status", "end_time"])
    realtime.broadcast_trip_event(trip, realtime.TRIP_ENDED)


# --------------------------------------------------------------------------
# Trip lifecycle
# --------------------------------------------------------------------------


def start_trip(driver, *, trip_id=None, bus_id=None, route_id=None, allow_reopen=False):
    """Start (or claim) a trip for ``driver``.

    Either pass ``trip_id`` (a trip an admin scheduled) or ``bus_id`` and
    optionally ``route_id`` (ad-hoc trip; defaults to the bus's route).
    ``allow_reopen`` keeps the legacy behaviour where a driver re-used the
    same trip id every day; new clients should start a fresh trip instead.
    """
    if driver.role != User.Role.DRIVER:
        raise TripError("Only drivers can start trips.", 403, "forbidden")
    org_id = driver.organization_id

    with transaction.atomic():
        if trip_id is not None:
            try:
                trip = _lock_trip(trip_id)
            except Trip.DoesNotExist:
                raise TripError("Trip not found.", 404, "not_found") from None
            if trip.organization_id != org_id:
                raise TripError("Trip not found.", 404, "not_found")
            if trip.driver_id and trip.driver_id != driver.id:
                raise TripError("This trip is assigned to another driver.", 403, "assigned_to_other")
            if trip.status == Trip.Status.ONGOING and trip.driver_id == driver.id:
                return trip  # idempotent: app retried / resumed
            if trip.status == Trip.Status.CANCELLED:
                raise TripError("This trip was cancelled by the admin.", 409, "cancelled")
            if trip.status == Trip.Status.COMPLETED and not allow_reopen:
                raise TripError("This trip is already completed.", 409, "completed")
        else:
            bus = Bus.objects.filter(pk=bus_id, organization_id=org_id, is_active=True).first()
            if bus is None:
                raise TripError("Bus not found.", 400, "bus_not_found")
            route_id = route_id or bus.default_route_id
            route = Route.objects.filter(pk=route_id, organization_id=org_id, is_active=True).first()
            if route is None:
                raise TripError("Choose a route for this trip.", 400, "route_not_found")
            trip = Trip(organization_id=org_id, bus=bus, route=route)

        now = timezone.now()

        # A driver can only drive one bus at a time: close anything they forgot to end.
        leftovers = (
            Trip.objects.select_for_update(of=("self",))
            .select_related("bus", "route", "driver")
            .filter(driver=driver, status=Trip.Status.ONGOING)
            .exclude(pk=trip.pk)
        )
        for other in leftovers:
            _finish(other, now)

        conflict = (
            Trip.objects.filter(bus_id=trip.bus_id, status=Trip.Status.ONGOING)
            .exclude(pk=trip.pk)
            .select_related("driver")
            .first()
        )
        if conflict:
            who = conflict.driver.get_full_name() or conflict.driver.username if conflict.driver else "another driver"
            raise TripError(
                f"Bus {trip.bus.registration_no} is already on trip #{conflict.id} ({who}).",
                409,
                "bus_busy",
            )

        trip.driver = driver
        trip.status = Trip.Status.ONGOING
        trip.start_time = now
        trip.end_time = None
        trip.has_issue = False
        trip.issue_text = ""
        trip.issue_reported_at = None
        trip.last_lat = trip.last_lon = trip.last_speed = trip.last_heading = None
        trip.last_location_at = trip.last_ping_at = None
        try:
            with transaction.atomic():
                trip.save()
        except IntegrityError:
            raise TripError("This bus or driver already has an ongoing trip.", 409, "conflict") from None

        realtime.broadcast_trip_event(trip, realtime.TRIP_STARTED)
    return trip


def _get_driver_trip(trip_id, driver):
    try:
        trip = _lock_trip(trip_id)
    except Trip.DoesNotExist:
        raise TripError("Trip not found.", 404, "not_found") from None
    if trip.organization_id != driver.organization_id:
        raise TripError("Trip not found.", 404, "not_found")
    if driver.role != User.Role.DRIVER or trip.driver_id != driver.id:
        raise TripError("This trip is not assigned to you.", 403, "forbidden")
    return trip


def end_trip(trip_id, driver=None):
    """Complete a trip. ``driver=None`` means a system/admin action."""
    with transaction.atomic():
        if driver is None:
            trip = _lock_trip(trip_id)
        else:
            trip = _get_driver_trip(trip_id, driver)
        if trip.status == Trip.Status.COMPLETED:
            return trip  # idempotent
        if trip.status != Trip.Status.ONGOING:
            raise TripError("This trip has not started.", 409, "not_ongoing")
        _finish(trip, timezone.now())
    return trip


def report_issue(trip_id, driver, text):
    text = (text or "").strip()[:500] or "Issue reported"
    with transaction.atomic():
        trip = _get_driver_trip(trip_id, driver)
        if trip.status != Trip.Status.ONGOING:
            raise TripError("Start the trip before reporting an issue.", 409, "not_ongoing")
        trip.has_issue = True
        trip.issue_text = text
        trip.issue_reported_at = timezone.now()
        trip.save(update_fields=["has_issue", "issue_text", "issue_reported_at"])
        realtime.broadcast_trip_event(trip, realtime.ISSUE_REPORTED)
    return trip


def resolve_issue(trip_id, driver):
    with transaction.atomic():
        trip = _get_driver_trip(trip_id, driver)
        trip.has_issue = False  # issue_text is kept as history
        trip.save(update_fields=["has_issue"])
        realtime.broadcast_trip_event(trip, realtime.ISSUE_RESOLVED)
    return trip


# --------------------------------------------------------------------------
# Location pings
# --------------------------------------------------------------------------


def _clean_float(value, lo=None, hi=None):
    if value is None:
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    if (lo is not None and value < lo) or (hi is not None and value > hi):
        return None
    return value


def record_pings(trip_id, driver, pings):
    """Store a batch of validated pings and publish the latest position.

    ``pings`` are dicts with ``lat``/``lon`` and optional ``speed`` (m/s),
    ``heading`` (deg), ``accuracy`` (m) and ``recorded_at`` (aware datetime).
    Returns a summary dict.
    """
    now = timezone.now()
    min_dist = settings.PING_MIN_DISTANCE_M
    heartbeat = settings.PING_HEARTBEAT_SECONDS
    max_accuracy = settings.PING_MAX_ACCURACY_M
    max_age = timedelta(hours=24)

    with transaction.atomic():
        trip = _get_driver_trip(trip_id, driver)
        if trip.status != Trip.Status.ONGOING:
            raise TripError("This trip is not running. Start a trip first.", 409, "not_ongoing")

        last_lat, last_lon, last_at = trip.last_lat, trip.last_lon, trip.last_location_at
        to_create = []
        newest = None
        ignored = 0

        for p in sorted(pings, key=lambda item: item.get("recorded_at") or now):
            accuracy = _clean_float(p.get("accuracy"), lo=0)
            if accuracy is not None and max_accuracy and accuracy > max_accuracy:
                ignored += 1
                continue
            recorded_at = p.get("recorded_at")
            if recorded_at is not None:
                if recorded_at > now + timedelta(minutes=5):
                    recorded_at = now  # device clock is ahead
                elif recorded_at < now - max_age:
                    ignored += 1  # stale offline backlog
                    continue
            point_time = recorded_at or now
            lat, lon = p["lat"], p["lon"]
            speed = _clean_float(p.get("speed"), lo=0, hi=MAX_PLAUSIBLE_SPEED_MPS)
            heading = _clean_float(p.get("heading"), lo=0, hi=360)

            if last_lat is not None and last_at is not None:
                dist = haversine_m(last_lat, last_lon, lat, lon)
                dt = (point_time - last_at).total_seconds()
                if dt < 0:
                    ignored += 1  # older than what we already have
                    continue
                if dist < min_dist and dt < heartbeat:
                    ignored += 1  # GPS jitter while stationary
                    continue
                if dt > 0:
                    implied = dist / dt
                    if implied > MAX_PLAUSIBLE_SPEED_MPS and dt < GLITCH_WINDOW_SECONDS:
                        ignored += 1  # teleport -> GPS glitch
                        continue
                    if speed is None:
                        speed = implied

            to_create.append(
                LocationPing(
                    trip_id=trip.id,
                    lat=lat,
                    lon=lon,
                    speed=speed,
                    heading=heading,
                    accuracy=accuracy,
                    recorded_at=recorded_at,
                    timestamp=now,
                )
            )
            last_lat, last_lon, last_at = lat, lon, point_time
            newest = (lat, lon, speed, heading, point_time)

        if to_create:
            LocationPing.objects.bulk_create(to_create)

        fields = {"last_ping_at": now}
        if newest:
            lat, lon, speed, heading, point_time = newest
            fields.update(
                last_lat=lat,
                last_lon=lon,
                last_speed=speed,
                last_heading=heading if heading is not None else trip.last_heading,
                last_location_at=point_time,
            )
        Trip.objects.filter(pk=trip.pk).update(**fields)
        for key, value in fields.items():
            setattr(trip, key, value)

        if trip.last_lat is not None:
            realtime.broadcast_trip_event(trip, realtime.BUS_LOCATION)

    return {"accepted": len(to_create), "ignored": ignored, "trip_id": trip.id, "status": trip.status}


# --------------------------------------------------------------------------
# Maintenance helpers
# --------------------------------------------------------------------------


def close_stale_trips(hours):
    """Complete ongoing trips that have not sent a location for ``hours``."""
    cutoff = timezone.now() - timedelta(hours=hours)
    stale_ids = list(
        Trip.objects.filter(status=Trip.Status.ONGOING)
        .filter(Q(last_ping_at__lt=cutoff) | Q(last_ping_at__isnull=True, start_time__lt=cutoff))
        .values_list("id", flat=True)
    )
    for trip_id in stale_ids:
        end_trip(trip_id)
    return len(stale_ids)


def prune_pings(days, batch_size=5000):
    """Delete location history older than ``days`` in small batches."""
    cutoff = timezone.now() - timedelta(days=days)
    total = 0
    while True:
        ids = list(LocationPing.objects.filter(timestamp__lt=cutoff).values_list("id", flat=True)[:batch_size])
        if not ids:
            return total
        deleted, _ = LocationPing.objects.filter(id__in=ids).delete()
        total += deleted


def route_path_from_trip(trip, min_distance_m=15.0):
    """Build a clean route polyline from a recorded trip's GPS track."""
    points = (
        LocationPing.objects.filter(trip=trip)
        .order_by("recorded_at", "timestamp", "id")
        .values_list("lat", "lon")
    )
    return simplify_track(points, min_distance_m=min_distance_m)
