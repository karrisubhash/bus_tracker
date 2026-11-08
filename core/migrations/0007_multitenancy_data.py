# Step 2/3: move existing single-college data into a default Organization.
#
# Customise the created organization with env vars before running migrate:
#   DEFAULT_ORG_NAME="Your College Name" DEFAULT_ORG_SLUG="yourcollege"
# (it can also be renamed later in the admin).

import os

from django.db import migrations
from django.db.models import Count, F
from django.utils import timezone


def forwards(apps, schema_editor):
    Organization = apps.get_model("core", "Organization")
    User = apps.get_model("core", "User")
    Bus = apps.get_model("core", "Bus")
    Route = apps.get_model("core", "Route")
    Trip = apps.get_model("core", "Trip")
    Group = apps.get_model("auth", "Group")

    has_data = User.objects.exists() or Bus.objects.exists() or Route.objects.exists() or Trip.objects.exists()
    if not has_data:
        return  # fresh install: nothing to migrate

    org = Organization.objects.order_by("id").first()
    if org is None:
        org = Organization.objects.create(
            name=os.environ.get("DEFAULT_ORG_NAME", "My College"),
            slug=os.environ.get("DEFAULT_ORG_SLUG", "default"),
            # Coordinates the single-college version had hard-coded in its maps.
            campus_name="Campus",
            campus_lat=17.91925,
            campus_lon=83.42445,
            map_zoom=13,
        )

    User.objects.filter(organization__isnull=True).update(organization=org)
    Bus.objects.filter(organization__isnull=True).update(organization=org)
    Route.objects.filter(organization__isnull=True).update(organization=org)
    Trip.objects.filter(organization__isnull=True).update(organization=org)

    # Existing college admins get the (org-scoped) admin site.
    group, _ = Group.objects.get_or_create(name="College admin")
    for user in User.objects.filter(role="admin", is_superuser=False):
        if not user.is_staff:
            user.is_staff = True
            user.save(update_fields=["is_staff"])
        user.groups.add(group)

    Trip.objects.filter(issue_text__isnull=True).update(issue_text="")
    Trip.objects.filter(start_time__isnull=False).update(created_at=F("start_time"))

    # Enforce "one ongoing trip per driver / per bus" before adding the constraints.
    now = timezone.now()
    for field in ("driver", "bus"):
        dupes = (
            Trip.objects.filter(status="ongoing", **{f"{field}__isnull": False})
            .values(field)
            .annotate(n=Count("id"))
            .filter(n__gt=1)
        )
        for row in dupes:
            ongoing = Trip.objects.filter(status="ongoing", **{field: row[field]}).order_by("-start_time", "-id")
            keep = ongoing.first()
            ongoing.exclude(pk=keep.pk).update(status="completed", end_time=now)

    # Carry the last known live position over from BusCurrentLocation (removed in 0008).
    BusCurrentLocation = apps.get_model("core", "BusCurrentLocation")
    for loc in BusCurrentLocation.objects.all():
        Trip.objects.filter(pk=loc.trip_id).update(
            last_lat=loc.lat, last_lon=loc.lon, last_location_at=loc.updated_at, last_ping_at=loc.updated_at
        )

class Migration(migrations.Migration):
    dependencies = [
        ("core", "0006_multitenancy_schema"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
