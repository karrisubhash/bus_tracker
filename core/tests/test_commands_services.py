from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone

from core.geo import haversine_m, normalize_path, simplify_track
from core.models import LocationPing, Organization, Trip, User

from .factories import BaseTestCase, make_org, make_trip, make_user


class GeoTests(BaseTestCase):
    def test_haversine(self):
        # One degree of latitude is ~111.2 km.
        self.assertAlmostEqual(haversine_m(0, 0, 1, 0) / 1000, 111.2, delta=0.2)

    def test_normalize_path_formats(self):
        self.assertEqual(normalize_path([[1, 2], [3, 4]]), [[1, 2], [3, 4]])
        self.assertEqual(normalize_path([{"lat": 1, "lng": 2}]), [[1, 2]])
        self.assertEqual(normalize_path(None), [])
        for bad in ([[17], [17]], [[100, 0]], "x", [["a", "b"]]):
            with self.assertRaises(ValueError):
                normalize_path(bad)

    def test_simplify_track(self):
        points = [(17.7, 83.3), (17.70001, 83.3), (17.701, 83.3), (17.702, 83.3)]
        self.assertEqual(len(simplify_track(points, 50)), 3)


class CommandTests(BaseTestCase):
    def test_maintenance_closes_stale_and_prunes(self):
        org = make_org()
        driver = make_user(org, User.Role.DRIVER)
        stale = make_trip(org, driver=driver, status=Trip.Status.ONGOING, start_time=timezone.now() - timedelta(hours=10),
                          last_ping_at=timezone.now() - timedelta(hours=6))
        fresh = make_trip(org, status=Trip.Status.ONGOING, start_time=timezone.now(), last_ping_at=timezone.now())
        LocationPing.objects.create(trip=fresh, lat=1, lon=1, timestamp=timezone.now() - timedelta(days=40))
        LocationPing.objects.create(trip=fresh, lat=1, lon=1)
        out = StringIO()
        call_command("maintenance", stdout=out)
        stale.refresh_from_db()
        fresh.refresh_from_db()
        self.assertEqual(stale.status, Trip.Status.COMPLETED)
        self.assertEqual(fresh.status, Trip.Status.ONGOING)
        self.assertEqual(LocationPing.objects.count(), 1)
        self.assertIn("Closed 1 stale trip", out.getvalue())

    def test_create_organization(self):
        out = StringIO()
        call_command("create_organization", name="Gamma Engineering College", admin_username="gamma-admin", campus_lat=17.0, campus_lon=82.0, stdout=out)
        org = Organization.objects.get(slug="gamma-engineering-college")
        admin = User.objects.get(username="gamma-admin")
        self.assertEqual(admin.organization, org)
        self.assertTrue(admin.is_staff)
        self.assertTrue(admin.must_change_password)
        self.assertIn("Temporary password", out.getvalue())

    @override_settings(DEBUG=True)
    def test_seed_demo_and_simulate(self):
        call_command("seed_demo", students=4, stdout=StringIO())
        org = Organization.objects.get(slug="demo")
        self.assertEqual(org.routes.count(), 2)
        self.assertEqual(User.objects.filter(organization=org, role="student").count(), 4)
        call_command("simulate_trip", org="demo", fast=True, speed_kmh=200, interval=1, stdout=StringIO())
        trip = Trip.objects.get(organization=org)
        self.assertEqual(trip.status, Trip.Status.COMPLETED)
        self.assertGreater(trip.pings.count(), 3)

    def test_seed_demo_refuses_in_production(self):
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            call_command("seed_demo", stdout=StringIO())
