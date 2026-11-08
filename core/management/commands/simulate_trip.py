import time
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core import services
from core.geo import haversine_m
from core.models import Bus, Organization, Route, User


def _interpolate(points, step_m):
    """Points every ``step_m`` metres along a polyline."""
    out = []
    for (lat1, lon1), (lat2, lon2) in zip(points, points[1:], strict=False):
        dist = haversine_m(lat1, lon1, lat2, lon2)
        steps = max(1, int(dist // step_m))
        for i in range(steps):
            t = i / steps
            out.append((lat1 + (lat2 - lat1) * t, lon1 + (lon2 - lon1) * t))
    out.append(tuple(points[-1]))
    return out


class Command(BaseCommand):
    help = "Drive a simulated bus along a route (live demo without a phone). Ctrl+C ends the trip."

    def add_arguments(self, parser):
        parser.add_argument("--org", required=True, help="Organization slug")
        parser.add_argument("--route", help="Route name (default: first route)")
        parser.add_argument("--bus", help="Bus registration (default: first free bus)")
        parser.add_argument("--driver", help="Driver username (default: first free driver)")
        parser.add_argument("--speed-kmh", type=float, default=35)
        parser.add_argument("--interval", type=float, default=3, help="Seconds between pings")
        parser.add_argument("--fast", action="store_true", help="Don't sleep; back-date timestamps (testing)")

    def handle(self, *args, **o):
        if o["interval"] <= 0 or o["speed_kmh"] <= 0:
            raise CommandError("--interval and --speed-kmh must be positive.")
        org = Organization.objects.filter(slug=o["org"]).first()
        if org is None:
            raise CommandError("Unknown organization.")
        routes = Route.objects.filter(organization=org, is_active=True)
        route = routes.filter(name=o["route"]).first() if o["route"] else routes.first()
        if route is None:
            raise CommandError("Route not found.")
        buses = Bus.objects.filter(organization=org, is_active=True).exclude(trips__status="ongoing")
        bus = buses.filter(registration_no=o["bus"]).first() if o["bus"] else buses.first()
        drivers = User.objects.filter(organization=org, role=User.Role.DRIVER, is_active=True)
        driver = drivers.filter(username=o["driver"]).first() if o["driver"] else drivers.exclude(trips__status="ongoing").first()
        if bus is None or driver is None:
            raise CommandError("No free bus or driver available.")

        path = route.path_points()
        if len(path) < 2:
            raise CommandError("Route needs a path or at least two stops.")
        speed = o["speed_kmh"] / 3.6
        points = _interpolate(path, speed * o["interval"])

        trip = services.start_trip(driver, bus_id=bus.id, route_id=route.id)
        self.stdout.write(self.style.SUCCESS(
            f"Trip #{trip.id}: {bus.registration_no} on '{route.name}' driven by {driver.username} ({len(points)} points)"
        ))
        base = timezone.now() - timedelta(seconds=len(points) * o["interval"])
        try:
            for i, (lat, lon) in enumerate(points):
                ping = {"lat": lat, "lon": lon, "speed": speed}
                if o["fast"]:
                    ping["recorded_at"] = base + timedelta(seconds=i * o["interval"])
                services.record_pings(trip.id, driver, [ping])
                if not o["fast"]:
                    self.stdout.write(f"  {lat:.5f}, {lon:.5f}")
                    time.sleep(o["interval"])
        except KeyboardInterrupt:
            self.stdout.write("Interrupted.")
        finally:
            services.end_trip(trip.id)
            self.stdout.write(self.style.SUCCESS(f"Trip #{trip.id} ended."))
