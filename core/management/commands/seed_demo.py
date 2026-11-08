from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import Bus, Organization, Route, Stop, User
from core.roles import sync_staff_access

CAMPUS = (17.91925, 83.42445)

ROUTES = {
    "Route 1 — City Centre": [
        ("Railway Station", 17.7215, 83.2900, "07:10"),
        ("RTC Complex", 17.7266, 83.3045, "07:18"),
        ("Maddilapalem", 17.7380, 83.3200, "07:26"),
        ("Hanumanthawaka", 17.7560, 83.3390, "07:35"),
        ("Madhurawada", 17.8160, 83.3680, "07:50"),
    ],
    "Route 2 — Beach Road": [
        ("RK Beach", 17.7140, 83.3230, "07:05"),
        ("MVP Colony", 17.7420, 83.3350, "07:15"),
        ("Sagar Nagar", 17.7690, 83.3600, "07:25"),
        ("Rushikonda", 17.7820, 83.3850, "07:32"),
        ("Bheemili Junction", 17.8650, 83.4200, "07:48"),
    ],
}


class Command(BaseCommand):
    help = "Create a demo college with routes, stops, buses, drivers and students (for sales demos / testing)."

    def add_arguments(self, parser):
        parser.add_argument("--slug", default="demo")
        parser.add_argument("--password", default="demo-pass-123", help="Password for every demo account")
        parser.add_argument("--students", type=int, default=20)
        parser.add_argument("--force", action="store_true", help="Allow running with DEBUG off")

    @transaction.atomic
    def handle(self, *args, **o):
        if not settings.DEBUG and not o["force"]:
            raise CommandError("Refusing to create demo accounts with DEBUG off. Pass --force if you mean it.")
        slug = o["slug"]
        if Organization.objects.filter(slug=slug).exists():
            raise CommandError(f"Organization '{slug}' already exists.")
        pw = o["password"]
        org = Organization.objects.create(
            name="Demo Institute of Technology",
            slug=slug,
            campus_name="Main Campus",
            campus_lat=CAMPUS[0],
            campus_lon=CAMPUS[1],
            map_zoom=12,
        )
        routes = []
        for name, stops in ROUTES.items():
            route = Route.objects.create(organization=org, name=name)
            for seq, (stop_name, lat, lon, time) in enumerate(stops, start=1):
                Stop.objects.create(route=route, name=stop_name, sequence=seq, lat=lat, lon=lon, scheduled_time=time)
            Stop.objects.create(route=route, name="College", sequence=len(stops) + 1, lat=CAMPUS[0], lon=CAMPUS[1], scheduled_time="08:15")
            routes.append(route)

        for i, route in enumerate(routes, start=1):
            Bus.objects.create(organization=org, registration_no=f"AP31 DM {1000 + i}", name=f"Bus {i}", capacity=52, default_route=route)

        admin = User.objects.create_user(f"{slug}-admin", password=pw, organization=org, role=User.Role.ADMIN, first_name="Transport", last_name="Office")
        sync_staff_access(admin)
        for i in (1, 2):
            User.objects.create_user(f"{slug}-driver{i}", password=pw, organization=org, role=User.Role.DRIVER, first_name=f"Driver {i}", phone=f"90000000{i:02d}")
        for i in range(1, o["students"] + 1):
            route = routes[i % len(routes)]
            stop = route.stops.all()[i % 5]
            User.objects.create_user(f"{slug}-student{i}", password=pw, organization=org, role=User.Role.STUDENT, route=route, stop=stop, first_name=f"Student {i}")

        self.stdout.write(self.style.SUCCESS(f"Demo college '{org.name}' created."))
        self.stdout.write(f"  admin:    {slug}-admin / {pw}")
        self.stdout.write(f"  drivers:  {slug}-driver1, {slug}-driver2 / {pw}")
        self.stdout.write(f"  students: {slug}-student1 … {slug}-student{o['students']} / {pw}")
        self.stdout.write(f"Simulate a moving bus:  python manage.py simulate_trip --org {slug}")
