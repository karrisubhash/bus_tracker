# Step 3/3: make organization mandatory, add integrity constraints / indexes, and drop
# BusCurrentLocation (the live position now lives on Trip; copied over in 0007).

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0007_multitenancy_data"),
    ]

    operations = [
        migrations.AlterField(
            model_name="bus",
            name="organization",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="buses", to="core.organization"
            ),
        ),
        migrations.AlterField(
            model_name="route",
            name="organization",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="routes", to="core.organization"
            ),
        ),
        migrations.AlterField(
            model_name="trip",
            name="organization",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="trips", to="core.organization"
            ),
        ),
        migrations.AlterField(
            model_name="trip",
            name="issue_text",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddConstraint(
            model_name="bus",
            constraint=models.UniqueConstraint(
                fields=("organization", "registration_no"), name="unique_bus_registration_per_org"
            ),
        ),
        migrations.AddConstraint(
            model_name="trip",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "ongoing")), fields=("driver",), name="one_ongoing_trip_per_driver"
            ),
        ),
        migrations.AddConstraint(
            model_name="trip",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "ongoing")), fields=("bus",), name="one_ongoing_trip_per_bus"
            ),
        ),
        migrations.AddIndex(
            model_name="trip",
            index=models.Index(fields=["organization", "status"], name="trip_org_status_idx"),
        ),
        migrations.AddIndex(
            model_name="trip",
            index=models.Index(fields=["route", "status"], name="trip_route_status_idx"),
        ),
        migrations.AddIndex(
            model_name="locationping",
            index=models.Index(fields=["trip", "-timestamp"], name="ping_trip_ts_idx"),
        ),
        migrations.AddIndex(
            model_name="locationping",
            index=models.Index(fields=["timestamp"], name="ping_ts_idx"),
        ),
        migrations.DeleteModel(name="BusCurrentLocation"),
    ]
