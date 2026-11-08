# Step 1/3 of the multi-tenancy upgrade: add new tables and nullable columns.
#
# Also drops Route.stops / Route.polyline. The committed 0003 migration stopped removing
# them, so depending on how a database was migrated the columns may or may not exist;
# they are dropped only if present (a leftover NOT NULL `stops` column would break inserts).

import django.core.validators
import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


LAT = [django.core.validators.MinValueValidator(-90), django.core.validators.MaxValueValidator(90)]
LON = [django.core.validators.MinValueValidator(-180), django.core.validators.MaxValueValidator(180)]


def drop_legacy_route_columns(apps, schema_editor):
    connection = schema_editor.connection
    with connection.cursor() as cursor:
        columns = {c.name for c in connection.introspection.get_table_description(cursor, "core_route")}
    for column in ("stops", "polyline"):
        if column in columns:
            schema_editor.execute(
                f"ALTER TABLE {schema_editor.quote_name('core_route')} DROP COLUMN {schema_editor.quote_name(column)}"
            )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0005_buscurrentlocation"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RemoveField(model_name="route", name="stops"),
                migrations.RemoveField(model_name="route", name="polyline"),
            ],
            database_operations=[migrations.RunPython(drop_legacy_route_columns, migrations.RunPython.noop)],
        ),
        migrations.CreateModel(
            name="Organization",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=200)),
                ("slug", models.SlugField(help_text="Short unique code for the college, e.g. 'gvpce'.", unique=True)),
                (
                    "is_active",
                    models.BooleanField(
                        default=True,
                        help_text="Users of an inactive organization cannot sign in (e.g. subscription ended).",
                    ),
                ),
                ("campus_name", models.CharField(blank=True, default="Campus", max_length=100)),
                ("campus_lat", models.FloatField(blank=True, null=True, validators=LAT)),
                ("campus_lon", models.FloatField(blank=True, null=True, validators=LON)),
                (
                    "map_zoom",
                    models.PositiveSmallIntegerField(
                        default=13,
                        validators=[
                            django.core.validators.MinValueValidator(3),
                            django.core.validators.MaxValueValidator(19),
                        ],
                    ),
                ),
                ("timezone", models.CharField(default="Asia/Kolkata", max_length=64)),
                ("contact_name", models.CharField(blank=True, max_length=100)),
                ("contact_email", models.EmailField(blank=True, max_length=254)),
                ("contact_phone", models.CharField(blank=True, max_length=20)),
                (
                    "max_buses",
                    models.PositiveIntegerField(
                        blank=True, help_text="Plan limit on active buses. Leave empty for unlimited.", null=True
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"ordering": ["name"]},
        ),
        migrations.CreateModel(
            name="Stop",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=100)),
                (
                    "sequence",
                    models.PositiveIntegerField(default=0, help_text="Order along the route (1 = first stop)."),
                ),
                ("lat", models.FloatField(validators=LAT)),
                ("lon", models.FloatField(validators=LON)),
                (
                    "scheduled_time",
                    models.TimeField(blank=True, help_text="Usual pickup time (optional).", null=True),
                ),
                (
                    "route",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="stops", to="core.route"
                    ),
                ),
            ],
            options={"ordering": ["route", "sequence", "id"]},
        ),
        # ---- User
        migrations.AddField(
            model_name="user",
            name="organization",
            field=models.ForeignKey(
                blank=True,
                help_text="Empty only for platform super-admins.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="users",
                to="core.organization",
            ),
        ),
        migrations.AddField(
            model_name="user", name="phone", field=models.CharField(blank=True, default="", max_length=20), preserve_default=False
        ),
        migrations.AddField(
            model_name="user",
            name="stop",
            field=models.ForeignKey(
                blank=True,
                help_text="Boarding stop (used for arrival estimates).",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="students",
                to="core.stop",
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="must_change_password",
            field=models.BooleanField(
                default=False, help_text="Ask the user to set a new password at next web sign-in."
            ),
        ),
        migrations.AlterField(
            model_name="user",
            name="role",
            field=models.CharField(
                choices=[("admin", "College admin"), ("driver", "Driver"), ("student", "Student")],
                db_index=True,
                default="student",
                max_length=10,
            ),
        ),
        # ---- Bus
        migrations.AlterModelOptions(
            name="bus", options={"ordering": ["registration_no"], "verbose_name_plural": "buses"}
        ),
        migrations.AddField(
            model_name="bus",
            name="organization",
            field=models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.PROTECT, related_name="buses", to="core.organization"
            ),
        ),
        migrations.AddField(
            model_name="bus",
            name="default_route",
            field=models.ForeignKey(
                blank=True,
                help_text="Pre-selected route when a driver starts a trip on this bus.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="core.route",
            ),
        ),
        migrations.AddField(model_name="bus", name="is_active", field=models.BooleanField(default=True)),
        migrations.AlterField(model_name="bus", name="registration_no", field=models.CharField(max_length=50)),
        # ---- Route
        migrations.AlterModelOptions(name="route", options={"ordering": ["name"]}),
        migrations.AddField(
            model_name="route",
            name="organization",
            field=models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.PROTECT, related_name="routes", to="core.organization"
            ),
        ),
        migrations.AddField(model_name="route", name="is_active", field=models.BooleanField(default=True)),
        migrations.AlterField(
            model_name="route",
            name="path",
            field=models.JSONField(
                blank=True,
                default=list,
                help_text=(
                    "Optional road path as [[lat, lon], ...]. If empty, the map joins the stops with "
                    "straight lines. Tip: drive the route once, then use the Trips action "
                    "'Use GPS track as route path'."
                ),
            ),
        ),
        # ---- Trip
        migrations.AlterModelOptions(name="trip", options={"ordering": ["-id"]}),
        migrations.AddField(
            model_name="trip",
            name="organization",
            field=models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.PROTECT, related_name="trips", to="core.organization"
            ),
        ),
        migrations.AddField(
            model_name="trip",
            name="created_at",
            field=models.DateTimeField(db_index=True, default=django.utils.timezone.now, editable=False),
        ),
        migrations.AddField(model_name="trip", name="issue_reported_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="trip", name="last_lat", field=models.FloatField(blank=True, null=True)),
        migrations.AddField(model_name="trip", name="last_lon", field=models.FloatField(blank=True, null=True)),
        migrations.AddField(
            model_name="trip", name="last_speed", field=models.FloatField(blank=True, help_text="m/s", null=True)
        ),
        migrations.AddField(model_name="trip", name="last_heading", field=models.FloatField(blank=True, null=True)),
        migrations.AddField(
            model_name="trip",
            name="last_location_at",
            field=models.DateTimeField(blank=True, help_text="Time of the last stored position.", null=True),
        ),
        migrations.AddField(
            model_name="trip",
            name="last_ping_at",
            field=models.DateTimeField(blank=True, help_text="Last time the driver app checked in.", null=True),
        ),
        migrations.AlterField(
            model_name="trip",
            name="bus",
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="trips", to="core.bus"),
        ),
        migrations.AlterField(
            model_name="trip",
            name="route",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="trips", to="core.route"
            ),
        ),
        # ---- LocationPing
        migrations.AlterModelOptions(name="locationping", options={}),
        migrations.AddField(
            model_name="locationping",
            name="accuracy",
            field=models.FloatField(blank=True, help_text="metres", null=True),
        ),
        migrations.AddField(
            model_name="locationping",
            name="recorded_at",
            field=models.DateTimeField(blank=True, help_text="Device time of the fix.", null=True),
        ),
        migrations.AlterField(
            model_name="locationping",
            name="timestamp",
            field=models.DateTimeField(default=django.utils.timezone.now, help_text="Server receive time."),
        ),
        migrations.AlterField(
            model_name="locationping", name="speed", field=models.FloatField(blank=True, help_text="m/s", null=True)
        ),
    ]
