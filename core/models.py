from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from .geo import normalize_path

LAT_VALIDATORS = [MinValueValidator(-90), MaxValueValidator(90)]
LON_VALIDATORS = [MinValueValidator(-180), MaxValueValidator(180)]


# ===================== ORGANIZATION (one per college / customer) =====================


class Organization(models.Model):
    name = models.CharField(max_length=200)
    slug = models.SlugField(
        max_length=50,
        unique=True,
        help_text="Short unique code for the college, e.g. 'gvpce'.",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Users of an inactive organization cannot sign in (e.g. subscription ended).",
    )

    campus_name = models.CharField(max_length=100, default="Campus", blank=True)
    campus_lat = models.FloatField(null=True, blank=True, validators=LAT_VALIDATORS)
    campus_lon = models.FloatField(null=True, blank=True, validators=LON_VALIDATORS)
    map_zoom = models.PositiveSmallIntegerField(
        default=13, validators=[MinValueValidator(3), MaxValueValidator(19)]
    )
    timezone = models.CharField(max_length=64, default="Asia/Kolkata")

    contact_name = models.CharField(max_length=100, blank=True)
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=20, blank=True)

    max_buses = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Plan limit on active buses. Leave empty for unlimited.",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if (self.campus_lat is None) != (self.campus_lon is None):
            raise ValidationError("Set both campus latitude and longitude, or neither.")


# ===================== USER =====================


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "admin", "College admin"
        DRIVER = "driver", "Driver"
        STUDENT = "student", "Student"

    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="users",
        help_text="Empty only for platform super-admins.",
    )
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.STUDENT, db_index=True)
    phone = models.CharField(max_length=20, blank=True)
    route = models.ForeignKey(
        "Route", on_delete=models.SET_NULL, null=True, blank=True, related_name="students"
    )
    stop = models.ForeignKey(
        "Stop",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="students",
        help_text="Boarding stop (used for arrival estimates).",
    )
    must_change_password = models.BooleanField(
        default=False, help_text="Ask the user to set a new password at next web sign-in."
    )

    def __str__(self):
        return f"{self.username} ({self.role})"

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    def clean(self):
        super().clean()
        if not self.is_superuser and self.organization_id is None:
            raise ValidationError({"organization": "Every non-superuser must belong to an organization."})
        if self.route_id and self.route.organization_id != self.organization_id:
            raise ValidationError({"route": "Route belongs to a different organization."})
        if self.stop_id:
            if not self.route_id:
                raise ValidationError({"stop": "Pick a route before picking a stop."})
            if self.stop.route_id != self.route_id:
                raise ValidationError({"stop": "This stop is not on the selected route."})


# ===================== ROUTE & STOPS =====================


class Route(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="routes")
    name = models.CharField(max_length=100)
    path = models.JSONField(
        default=list,
        blank=True,
        help_text=(
            "Optional road path as [[lat, lon], ...]. If empty, the map joins the stops with "
            "straight lines. Tip: drive the route once, then use the Trips action "
            "'Use GPS track as route path'."
        ),
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        try:
            self.path = normalize_path(self.path)
        except ValueError as exc:
            raise ValidationError({"path": str(exc)}) from None

    def path_points(self, stops=None):
        """Normalised polyline: stored path, else the stops in order."""
        try:
            points = normalize_path(self.path)
        except ValueError:
            points = []
        if len(points) >= 2:
            return points
        stops = stops if stops is not None else self.stops.all()
        return [[s.lat, s.lon] for s in stops]


class Stop(models.Model):
    route = models.ForeignKey(Route, on_delete=models.CASCADE, related_name="stops")
    name = models.CharField(max_length=100)
    sequence = models.PositiveIntegerField(default=0, help_text="Order along the route (1 = first stop).")
    lat = models.FloatField(validators=LAT_VALIDATORS)
    lon = models.FloatField(validators=LON_VALIDATORS)
    scheduled_time = models.TimeField(null=True, blank=True, help_text="Usual pickup time (optional).")

    class Meta:
        ordering = ["route", "sequence", "id"]

    def __str__(self):
        return f"{self.name} ({self.route.name})"


# ===================== BUS =====================


class Bus(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="buses")
    registration_no = models.CharField(max_length=50)
    name = models.CharField(max_length=100, blank=True)
    capacity = models.PositiveIntegerField(default=0)
    default_route = models.ForeignKey(
        Route,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Pre-selected route when a driver starts a trip on this bus.",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["registration_no"]
        verbose_name_plural = "buses"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "registration_no"], name="unique_bus_registration_per_org"
            ),
        ]

    def __str__(self):
        return f"{self.registration_no} — {self.name or 'Bus'}"

    def clean(self):
        super().clean()
        if not self.organization_id:
            return
        same = Bus.objects.filter(
            organization_id=self.organization_id, registration_no__iexact=self.registration_no
        ).exclude(pk=self.pk)
        if same.exists():
            raise ValidationError({"registration_no": "A bus with this registration number already exists."})
        if self.default_route_id and self.default_route.organization_id != self.organization_id:
            raise ValidationError({"default_route": "Route belongs to a different organization."})
        limit = self.organization.max_buses
        if limit is not None and self.is_active:
            active = Bus.objects.filter(organization_id=self.organization_id, is_active=True).exclude(pk=self.pk)
            if active.count() >= limit:
                raise ValidationError(
                    f"Your plan allows {limit} active buses. Deactivate a bus or contact support to upgrade."
                )


# ===================== TRIP =====================


class Trip(models.Model):
    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        ONGOING = "ongoing", "Ongoing"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="trips")
    bus = models.ForeignKey(Bus, on_delete=models.PROTECT, related_name="trips")
    driver = models.ForeignKey(
        "User",
        limit_choices_to={"role": "driver"},
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="trips",
    )
    route = models.ForeignKey(Route, on_delete=models.PROTECT, related_name="trips")

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SCHEDULED)
    created_at = models.DateTimeField(default=timezone.now, editable=False, db_index=True)
    start_time = models.DateTimeField(null=True, blank=True)
    end_time = models.DateTimeField(null=True, blank=True)

    has_issue = models.BooleanField(default=False)
    issue_text = models.TextField(blank=True, default="")
    issue_reported_at = models.DateTimeField(null=True, blank=True)

    # Denormalised "current position" so live views never scan ping history.
    last_lat = models.FloatField(null=True, blank=True)
    last_lon = models.FloatField(null=True, blank=True)
    last_speed = models.FloatField(null=True, blank=True, help_text="m/s")
    last_heading = models.FloatField(null=True, blank=True)
    last_location_at = models.DateTimeField(null=True, blank=True, help_text="Time of the last stored position.")
    last_ping_at = models.DateTimeField(null=True, blank=True, help_text="Last time the driver app checked in.")

    class Meta:
        ordering = ["-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["driver"], condition=Q(status="ongoing"), name="one_ongoing_trip_per_driver"
            ),
            models.UniqueConstraint(
                fields=["bus"], condition=Q(status="ongoing"), name="one_ongoing_trip_per_bus"
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status"], name="trip_org_status_idx"),
            models.Index(fields=["route", "status"], name="trip_route_status_idx"),
        ]

    def __str__(self):
        route = self.route.name if self.route_id else "-"
        return f"Trip {self.id} — {self.bus} — {route} ({self.status})"

    def save(self, *args, **kwargs):
        if not self.organization_id and self.bus_id:
            self.organization_id = Bus.objects.values_list("organization_id", flat=True).get(pk=self.bus_id)
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if self.bus_id and not self.organization_id:
            self.organization_id = self.bus.organization_id
        org_id = self.organization_id
        if self.bus_id and self.bus.organization_id != org_id:
            raise ValidationError({"bus": "Bus belongs to a different organization."})
        if self.route_id and self.route.organization_id != org_id:
            raise ValidationError({"route": "Route belongs to a different organization."})
        if self.driver_id:
            if self.driver.organization_id != org_id:
                raise ValidationError({"driver": "Driver belongs to a different organization."})
            if self.driver.role != User.Role.DRIVER:
                raise ValidationError({"driver": "Selected user is not a driver."})
        if self.status == self.Status.ONGOING:
            busy = Trip.objects.filter(status=self.Status.ONGOING).exclude(pk=self.pk)
            if self.bus_id and busy.filter(bus_id=self.bus_id).exists():
                raise ValidationError({"bus": "This bus already has an ongoing trip."})
            if self.driver_id and busy.filter(driver_id=self.driver_id).exists():
                raise ValidationError({"driver": "This driver already has an ongoing trip."})


# ===================== LOCATION PING (history) =====================


class LocationPing(models.Model):
    trip = models.ForeignKey(Trip, on_delete=models.CASCADE, related_name="pings")
    lat = models.FloatField()
    lon = models.FloatField()
    speed = models.FloatField(null=True, blank=True, help_text="m/s")
    heading = models.FloatField(null=True, blank=True)
    accuracy = models.FloatField(null=True, blank=True, help_text="metres")
    recorded_at = models.DateTimeField(null=True, blank=True, help_text="Device time of the fix.")
    timestamp = models.DateTimeField(default=timezone.now, help_text="Server receive time.")

    class Meta:
        indexes = [
            models.Index(fields=["trip", "-timestamp"], name="ping_trip_ts_idx"),
            models.Index(fields=["timestamp"], name="ping_ts_idx"),
        ]

    def __str__(self):
        return f"Ping {self.id} — Trip {self.trip_id}"
