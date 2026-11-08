import math
from datetime import UTC, datetime

from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer


def _iso(value):
    return value.isoformat() if value else None


# --------------------------------------------------------------------------
# Plain payload builders (fast, explicit, no N+1 surprises)
# --------------------------------------------------------------------------


def org_payload(org):
    if org is None:
        return None
    campus = None
    if org.campus_lat is not None and org.campus_lon is not None:
        campus = {"name": org.campus_name or "Campus", "lat": org.campus_lat, "lon": org.campus_lon}
    return {
        "id": org.id,
        "name": org.name,
        "slug": org.slug,
        "campus": campus,
        "map_zoom": org.map_zoom,
        "timezone": org.timezone,
    }


def stop_payload(stop):
    if stop is None:
        return None
    return {
        "id": stop.id,
        "name": stop.name,
        "sequence": stop.sequence,
        "lat": stop.lat,
        "lon": stop.lon,
        "scheduled_time": stop.scheduled_time.strftime("%H:%M") if stop.scheduled_time else None,
    }


def route_payload(route):
    stops = list(route.stops.all())
    return {
        "id": route.id,
        "name": route.name,
        "path": route.path_points(stops),
        "stops": [stop_payload(s) for s in stops],
    }


def user_payload(user):
    data = {
        "id": user.id,
        "username": user.username,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "name": user.display_name,
        "email": user.email,
        "phone": user.phone,
        "role": user.role,
        "must_change_password": user.must_change_password,
        "organization": org_payload(user.organization),
    }
    if user.role == "student":
        data["route"] = {"id": user.route.id, "name": user.route.name} if user.route_id else None
        data["stop"] = stop_payload(user.stop) if user.stop_id else None
    return data


def trip_payload(trip):
    driver = trip.driver
    location = None
    if trip.last_lat is not None:
        location = {
            "lat": trip.last_lat,
            "lon": trip.last_lon,
            "speed": trip.last_speed,
            "heading": trip.last_heading,
            "recorded_at": _iso(trip.last_location_at),
            "updated_at": _iso(trip.last_ping_at),
        }
    return {
        "id": trip.id,
        "trip_id": trip.id,
        "status": trip.status,
        "bus": {"id": trip.bus.id, "registration_no": trip.bus.registration_no, "name": trip.bus.name},
        "route": {"id": trip.route.id, "name": trip.route.name},
        "driver": (
            {"id": driver.id, "name": driver.display_name, "username": driver.username, "phone": driver.phone}
            if driver
            else None
        ),
        "created_at": _iso(trip.created_at),
        "start_time": _iso(trip.start_time),
        "end_time": _iso(trip.end_time),
        "has_issue": trip.has_issue,
        "issue_text": trip.issue_text,
        "issue_reported_at": _iso(trip.issue_reported_at),
        "last_ping_at": _iso(trip.last_ping_at),
        "location": location,
    }


# --------------------------------------------------------------------------
# Auth
# --------------------------------------------------------------------------


class MyTokenObtainPairSerializer(TokenObtainPairSerializer):
    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token["username"] = user.username
        token["role"] = user.role
        token["org"] = user.organization_id
        return token

    def validate(self, attrs):
        data = super().validate(attrs)
        data["user"] = user_payload(self.user)
        return data


# --------------------------------------------------------------------------
# Input validation
# --------------------------------------------------------------------------


class FlexibleTimestampField(serializers.Field):
    """ISO-8601 string or epoch seconds / milliseconds (React Native gives ms)."""

    default_error_messages = {"invalid": "Enter an ISO-8601 datetime or epoch milliseconds."}

    def to_internal_value(self, data):
        if data in (None, ""):
            return None
        if isinstance(data, (int, float)) and not isinstance(data, bool):
            if not math.isfinite(data):
                self.fail("invalid")
            seconds = data / 1000 if data > 1e11 else data
            try:
                return datetime.fromtimestamp(seconds, tz=UTC)
            except (OverflowError, OSError, ValueError):
                self.fail("invalid")
        if isinstance(data, str):
            parsed = parse_datetime(data)
            if parsed is None:
                self.fail("invalid")
            if timezone.is_naive(parsed):
                parsed = timezone.make_aware(parsed, UTC)
            return parsed
        self.fail("invalid")

    def to_representation(self, value):
        return _iso(value)


class PingSerializer(serializers.Serializer):
    lat = serializers.FloatField(min_value=-90, max_value=90)
    lon = serializers.FloatField(min_value=-180, max_value=180)
    speed = serializers.FloatField(required=False, allow_null=True)
    heading = serializers.FloatField(required=False, allow_null=True)
    accuracy = serializers.FloatField(required=False, allow_null=True)
    recorded_at = FlexibleTimestampField(required=False, allow_null=True)
    timestamp = FlexibleTimestampField(required=False, allow_null=True, write_only=True)

    def validate(self, attrs):
        if not (math.isfinite(attrs["lat"]) and math.isfinite(attrs["lon"])):
            raise serializers.ValidationError("Coordinates must be finite numbers.")
        alias = attrs.pop("timestamp", None)
        if attrs.get("recorded_at") is None and alias is not None:
            attrs["recorded_at"] = alias
        return attrs


class PingBatchSerializer(serializers.Serializer):
    pings = PingSerializer(many=True, allow_empty=False, max_length=settings.PING_MAX_BATCH)


class StartTripSerializer(serializers.Serializer):
    trip_id = serializers.IntegerField(required=False, min_value=1)
    bus_id = serializers.IntegerField(required=False, min_value=1)
    route_id = serializers.IntegerField(required=False, min_value=1, allow_null=True)

    def validate(self, attrs):
        if not attrs.get("trip_id") and not attrs.get("bus_id"):
            raise serializers.ValidationError("Provide either trip_id or bus_id.")
        return attrs


class IssueSerializer(serializers.Serializer):
    issue = serializers.CharField(required=False, allow_blank=True, max_length=500, default="")
