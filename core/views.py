"""REST API (mounted at /api/v1/ and, for already-installed apps, /api/)."""

from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView

from . import ratelimit, services
from .models import Bus, LocationPing, Route, Trip, User
from .permissions import (
    ActiveOrgMember,
    IsCollegeAdmin,
    IsDriver,
    IsStudent,
    can_view_route,
    can_view_trip,
)
from .realtime import trip_live_payload
from .serializers import (
    IssueSerializer,
    MyTokenObtainPairSerializer,
    PingBatchSerializer,
    PingSerializer,
    StartTripSerializer,
    route_payload,
    stop_payload,
    trip_payload,
    user_payload,
)
from .services import TripError

TRIP_RELATED = ("bus", "route", "driver")


def _error(exc):
    return Response({"detail": exc.message, "code": exc.code}, status=exc.status_code)


def _not_found():
    return Response({"detail": "Not found.", "code": "not_found"}, status=404)


# ==========================================================================
# Auth
# ==========================================================================


class LoginView(TokenObtainPairView):
    """POST username/password -> access + refresh tokens + user profile."""

    serializer_class = MyTokenObtainPairSerializer
    throttle_classes = ()  # failures are throttled by core.ratelimit instead

    def post(self, request, *args, **kwargs):
        username = request.data.get("username") if hasattr(request.data, "get") else None
        if ratelimit.is_locked_out(request, username):
            return Response({"detail": ratelimit.LOCKOUT_MESSAGE, "code": "locked_out"}, status=429)
        return super().post(request, *args, **kwargs)


@api_view(["GET"])
@permission_classes([ActiveOrgMember])
def me(request):
    return Response(user_payload(request.user))


# ==========================================================================
# Driver
# ==========================================================================


@api_view(["GET"])
@permission_classes([IsDriver])
def driver_trips(request):
    user = request.user
    base = Trip.objects.select_related(*TRIP_RELATED)
    ongoing = base.filter(driver=user, status=Trip.Status.ONGOING).first()
    scheduled = (
        base.filter(organization_id=user.organization_id, status=Trip.Status.SCHEDULED)
        .filter(Q(driver=user) | Q(driver__isnull=True))
        .order_by("created_at")[:50]
    )
    recent = base.filter(driver=user, status=Trip.Status.COMPLETED).order_by("-end_time")[:10]
    return Response(
        {
            "ongoing": trip_payload(ongoing) if ongoing else None,
            "scheduled": [trip_payload(t) for t in scheduled],
            "recent": [trip_payload(t) for t in recent],
        }
    )


@api_view(["GET"])
@permission_classes([IsDriver])
def driver_options(request):
    org_id = request.user.organization_id
    busy = set(
        Trip.objects.filter(organization_id=org_id, status=Trip.Status.ONGOING).values_list("bus_id", flat=True)
    )
    buses = Bus.objects.filter(organization_id=org_id, is_active=True)
    routes = Route.objects.filter(organization_id=org_id, is_active=True)
    return Response(
        {
            "buses": [
                {
                    "id": b.id,
                    "registration_no": b.registration_no,
                    "name": b.name,
                    "default_route_id": b.default_route_id,
                    "busy": b.id in busy,
                }
                for b in buses
            ],
            "routes": [{"id": r.id, "name": r.name} for r in routes],
        }
    )


@api_view(["POST"])
@permission_classes([IsDriver])
def driver_start_trip(request):
    serializer = StartTripSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    try:
        trip = services.start_trip(request.user, **serializer.validated_data)
    except TripError as exc:
        return _error(exc)
    return Response(trip_payload(trip), status=201)


@api_view(["POST"])
@permission_classes([IsDriver])
def claim_trip(request, trip_id):
    """Legacy: v1 driver app typed a trip id and re-used it daily."""
    try:
        trip = services.start_trip(request.user, trip_id=trip_id, allow_reopen=True)
    except TripError as exc:
        return _error(exc)
    return Response({"detail": "Trip claimed successfully", "trip": trip_payload(trip)})


class PingThrottle(UserRateThrottle):
    scope = "pings"


class LocationPingCreateView(APIView):
    """Accepts one ping ``{lat, lon, ...}`` or a batch ``{"pings": [...]}``."""

    permission_classes = [IsDriver]
    throttle_classes = [PingThrottle]

    def post(self, request, trip_id):
        data = request.data
        if isinstance(data, list):
            data = {"pings": data}
        if isinstance(data, dict) and "pings" in data:
            serializer = PingBatchSerializer(data=data)
            serializer.is_valid(raise_exception=True)
            pings = serializer.validated_data["pings"]
        else:
            serializer = PingSerializer(data=data)
            serializer.is_valid(raise_exception=True)
            pings = [serializer.validated_data]
        try:
            result = services.record_pings(trip_id, request.user, pings)
        except TripError as exc:
            return _error(exc)
        return Response(result, status=201)


@api_view(["POST"])
@permission_classes([IsDriver])
def end_trip(request, trip_id):
    try:
        trip = services.end_trip(trip_id, driver=request.user)
    except TripError as exc:
        return _error(exc)
    return Response({"detail": "Trip ended", "trip": trip_payload(trip)})


@api_view(["POST"])
@permission_classes([IsDriver])
def report_issue(request, trip_id):
    serializer = IssueSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    try:
        trip = services.report_issue(trip_id, request.user, serializer.validated_data["issue"])
    except TripError as exc:
        return _error(exc)
    return Response({"detail": "Issue reported", "trip": trip_payload(trip)})


@api_view(["POST"])
@permission_classes([IsDriver])
def resolve_issue(request, trip_id):
    try:
        trip = services.resolve_issue(trip_id, request.user)
    except TripError as exc:
        return _error(exc)
    return Response({"detail": "Issue resolved", "trip": trip_payload(trip)})


# ==========================================================================
# Shared (role-scoped)
# ==========================================================================


@api_view(["GET"])
@permission_classes([ActiveOrgMember])
def trip_list(request):
    user = request.user
    qs = Trip.objects.select_related(*TRIP_RELATED).filter(organization_id=user.organization_id)
    if user.role == User.Role.DRIVER:
        qs = qs.filter(Q(driver=user) | Q(driver__isnull=True, status=Trip.Status.SCHEDULED))
    elif user.role == User.Role.STUDENT:
        qs = qs.filter(route_id=user.route_id, status=Trip.Status.ONGOING) if user.route_id else qs.none()
        # Students get the public view: no driver phone/username.
        return Response([trip_live_payload(t, public=True) for t in qs.order_by("-id")[:100]])
    return Response([trip_payload(t) for t in qs.order_by("-id")[:100]])


@api_view(["GET"])
@permission_classes([ActiveOrgMember])
def latest_ping(request, trip_id):
    trip = Trip.objects.select_related(*TRIP_RELATED).filter(pk=trip_id).first()
    if trip is None or not can_view_trip(request.user, trip):
        return _not_found()
    if trip.last_lat is None:
        return Response({"detail": "No ping yet", "status": trip.status})
    return Response(
        {
            "lat": trip.last_lat,
            "lon": trip.last_lon,
            "speed": trip.last_speed,
            "heading": trip.last_heading,
            "timestamp": trip.last_ping_at.isoformat() if trip.last_ping_at else None,
            "status": trip.status,
            "has_issue": trip.has_issue,
        }
    )


@api_view(["GET"])
@permission_classes([ActiveOrgMember])
def trip_route_path(request, trip_id):
    trip = Trip.objects.select_related(*TRIP_RELATED).filter(pk=trip_id).first()
    if trip is None or not can_view_trip(request.user, trip):
        return _not_found()
    return Response(route_payload(trip.route))


@api_view(["GET"])
@permission_classes([ActiveOrgMember])
def route_detail(request, route_id):
    route = Route.objects.filter(pk=route_id).prefetch_related("stops").first()
    if route is None or not can_view_route(request.user, route):
        return _not_found()
    return Response(route_payload(route))


# ==========================================================================
# Student
# ==========================================================================


@api_view(["GET"])
@permission_classes([IsStudent])
def my_bus(request):
    user = request.user
    if not user.route_id:
        return Response(
            {"detail": "No route assigned. Please contact your transport office.", "code": "no_route"},
            status=404,
        )
    trips = list(
        Trip.objects.select_related(*TRIP_RELATED)
        .filter(route_id=user.route_id, status=Trip.Status.ONGOING)
        .order_by("-start_time")
    )
    if not trips:
        return Response(
            {
                "detail": "No bus is running on your route right now.",
                "code": "no_active_trip",
                "route": user.route.name,
                "stop": stop_payload(user.stop),
            },
            status=404,
        )
    data = trip_live_payload(trips[0], public=True)  # keeps legacy keys: trip_id, route
    data["trips"] = [trip_live_payload(t, public=True) for t in trips]
    data["stop"] = stop_payload(user.stop)
    return Response(data)


# ==========================================================================
# College admin
# ==========================================================================


class TripPagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 200


@api_view(["GET"])
@permission_classes([IsCollegeAdmin])
def admin_trips(request, forced_status=None):
    params = request.query_params
    qs = Trip.objects.select_related(*TRIP_RELATED).filter(organization_id=request.user.organization_id)
    status_value = forced_status or params.get("status")
    if status_value in Trip.Status.values:
        qs = qs.filter(status=status_value)
    if params.get("has_issue") in ("1", "true"):
        qs = qs.filter(has_issue=True)
    day = parse_date(params.get("date") or "")
    if day:
        qs = qs.filter(Q(start_time__date=day) | Q(start_time__isnull=True, created_at__date=day))
    for field in ("route", "bus", "driver"):
        value = params.get(field)
        if value and value.isdigit():
            qs = qs.filter(**{f"{field}_id": int(value)})
    search = (params.get("q") or "").strip()
    if search:
        qs = qs.filter(
            Q(bus__registration_no__icontains=search)
            | Q(route__name__icontains=search)
            | Q(driver__username__icontains=search)
            | Q(driver__first_name__icontains=search)
        )
    paginator = TripPagination()
    page = paginator.paginate_queryset(qs.order_by("-id"), request)
    return paginator.get_paginated_response([trip_payload(t) for t in page])


def _ongoing_for_org(org_id):
    return Trip.objects.select_related(*TRIP_RELATED).filter(organization_id=org_id, status=Trip.Status.ONGOING)


@api_view(["GET"])
@permission_classes([IsCollegeAdmin])
def admin_live_locations(request):
    return Response([trip_live_payload(t) for t in _ongoing_for_org(request.user.organization_id)])


@api_view(["GET"])
@permission_classes([IsCollegeAdmin])
def admin_ongoing_trips(request):
    return Response([trip_payload(t) for t in _ongoing_for_org(request.user.organization_id)])


@api_view(["GET"])
@permission_classes([IsCollegeAdmin])
def admin_stats(request):
    org_id = request.user.organization_id
    today = timezone.localdate()
    people = User.objects.filter(organization_id=org_id, is_active=True).aggregate(
        students=Count("id", filter=Q(role=User.Role.STUDENT)),
        drivers=Count("id", filter=Q(role=User.Role.DRIVER)),
        students_without_route=Count("id", filter=Q(role=User.Role.STUDENT, route__isnull=True)),
    )
    trips = Trip.objects.filter(organization_id=org_id).aggregate(
        ongoing=Count("id", filter=Q(status=Trip.Status.ONGOING)),
        open_issues=Count("id", filter=Q(status=Trip.Status.ONGOING, has_issue=True)),
        today=Count("id", filter=Q(start_time__date=today)),
    )
    return Response(
        {
            "buses": Bus.objects.filter(organization_id=org_id, is_active=True).count(),
            "routes": Route.objects.filter(organization_id=org_id, is_active=True).count(),
            **people,
            "ongoing_trips": trips["ongoing"],
            "open_issues": trips["open_issues"],
            "trips_today": trips["today"],
        }
    )


@api_view(["POST"])
@permission_classes([IsCollegeAdmin])
@throttle_classes([UserRateThrottle])
def delete_all_pings(request):
    """Delete this college's GPS history for finished trips."""
    deleted, _ = (
        LocationPing.objects.filter(trip__organization_id=request.user.organization_id)
        .exclude(trip__status=Trip.Status.ONGOING)
        .delete()
    )
    return Response({"message": "Location history deleted", "deleted_count": deleted})


@api_view(["GET"])
@permission_classes([IsCollegeAdmin])
def admin_trip_detail(request, trip_id):
    trip = get_object_or_404(
        Trip.objects.select_related(*TRIP_RELATED), pk=trip_id, organization_id=request.user.organization_id
    )
    track = list(
        LocationPing.objects.filter(trip=trip).order_by("recorded_at", "timestamp", "id").values_list("lat", "lon")[:5000]
    )
    data = trip_payload(trip)
    data["track"] = [[lat, lon] for lat, lon in track]
    return Response(data)
