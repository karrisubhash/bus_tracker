"""Tenant isolation and role scoping — the most important tests for a multi-college SaaS."""

from django.utils import timezone

from core.models import Trip, User

from .factories import BaseTestCase, jwt_client, make_bus, make_org, make_route, make_trip, make_user


class ScopingTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.org_a, self.org_b = make_org(), make_org()
        self.route_a1, self.route_a2 = make_route(self.org_a), make_route(self.org_a)
        self.route_b = make_route(self.org_b)
        self.driver_a = make_user(self.org_a, User.Role.DRIVER)
        self.trip_a1 = make_trip(
            self.org_a, route=self.route_a1, driver=self.driver_a, status=Trip.Status.ONGOING,
            start_time=timezone.now(), last_lat=17.7, last_lon=83.3, last_ping_at=timezone.now(),
        )
        self.trip_a2 = make_trip(self.org_a, route=self.route_a2, status=Trip.Status.ONGOING, start_time=timezone.now())
        self.trip_b = make_trip(self.org_b, route=self.route_b, status=Trip.Status.ONGOING, start_time=timezone.now())
        self.admin_a = jwt_client(make_user(self.org_a, User.Role.ADMIN))
        self.student_a1 = jwt_client(make_user(self.org_a, User.Role.STUDENT, route=self.route_a1))

    def test_admin_live_locations_only_own_org(self):
        ids = {t["trip_id"] for t in self.admin_a.get("/api/v1/admin/live-locations/").data}
        self.assertEqual(ids, {self.trip_a1.id, self.trip_a2.id})

    def test_admin_trips_only_own_org(self):
        data = self.admin_a.get("/api/v1/admin/trips/").data
        self.assertEqual(data["count"], 2)
        self.assertNotIn(self.trip_b.id, [t["id"] for t in data["results"]])

    def test_admin_trip_filters(self):
        data = self.admin_a.get(f"/api/v1/admin/trips/?route={self.route_a2.id}").data
        self.assertEqual([t["id"] for t in data["results"]], [self.trip_a2.id])
        self.assertEqual(self.admin_a.get("/api/v1/admin/trips/?status=completed").data["count"], 0)

    def test_admin_cannot_read_other_org_trip_or_route(self):
        self.assertEqual(self.admin_a.get(f"/api/v1/trips/{self.trip_b.id}/latest_ping/").status_code, 404)
        self.assertEqual(self.admin_a.get(f"/api/v1/trips/{self.trip_b.id}/route-path/").status_code, 404)
        self.assertEqual(self.admin_a.get(f"/api/v1/routes/{self.route_b.id}/").status_code, 404)
        self.assertEqual(self.admin_a.get(f"/api/v1/admin/trips/{self.trip_b.id}/").status_code, 404)

    def test_student_sees_only_own_route(self):
        self.assertEqual(self.student_a1.get(f"/api/v1/trips/{self.trip_a1.id}/latest_ping/").status_code, 200)
        self.assertEqual(self.student_a1.get(f"/api/v1/trips/{self.trip_a2.id}/latest_ping/").status_code, 404)
        self.assertEqual(self.student_a1.get(f"/api/v1/routes/{self.route_a2.id}/").status_code, 404)
        self.assertEqual(self.student_a1.get(f"/api/v1/routes/{self.route_a1.id}/").status_code, 200)

    def test_student_cannot_use_admin_api(self):
        for url in ("/api/v1/admin/live-locations/", "/api/v1/admin/trips/", "/api/v1/admin/stats/"):
            self.assertEqual(self.student_a1.get(url).status_code, 403, url)

    def test_my_bus(self):
        data = self.student_a1.get("/api/v1/student/my-bus/").data
        self.assertEqual(data["trip_id"], self.trip_a1.id)
        self.assertEqual(data["lat"], 17.7)
        self.assertEqual(len(data["trips"]), 1)

    def test_my_bus_without_route_or_trip(self):
        no_route = jwt_client(make_user(self.org_a, User.Role.STUDENT))
        self.assertEqual(no_route.get("/api/v1/student/my-bus/").data["code"], "no_route")
        idle_route = make_route(self.org_a)
        idle = jwt_client(make_user(self.org_a, User.Role.STUDENT, route=idle_route))
        res = idle.get("/api/v1/student/my-bus/")
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.data["code"], "no_active_trip")

    def test_route_payload_falls_back_to_stops(self):
        data = self.student_a1.get(f"/api/v1/routes/{self.route_a1.id}/").data
        self.assertEqual(len(data["stops"]), 2)
        self.assertEqual(data["path"], [[s["lat"], s["lon"]] for s in data["stops"]])

    def test_admin_stats(self):
        make_bus(self.org_b)
        data = self.admin_a.get("/api/v1/admin/stats/").data
        self.assertEqual(data["ongoing_trips"], 2)
        self.assertEqual(data["buses"], 2)
        self.assertEqual(data["students"], 1)

    def test_delete_pings_only_touches_own_org(self):
        from core.models import LocationPing

        done_a = make_trip(self.org_a, status=Trip.Status.COMPLETED)
        done_b = make_trip(self.org_b, status=Trip.Status.COMPLETED)
        LocationPing.objects.create(trip=done_a, lat=1, lon=1)
        LocationPing.objects.create(trip=done_b, lat=1, lon=1)
        LocationPing.objects.create(trip=self.trip_a1, lat=1, lon=1)  # ongoing: kept
        res = self.admin_a.post("/api/v1/admin/delete-all-pings/")
        self.assertEqual(res.data["deleted_count"], 1)
        self.assertEqual(LocationPing.objects.count(), 2)


class PrivacyTests(BaseTestCase):
    def test_students_do_not_get_driver_phone_or_username(self):
        org = make_org()
        route = make_route(org)
        driver = make_user(org, User.Role.DRIVER, phone="9999999999")
        make_trip(org, route=route, driver=driver, status=Trip.Status.ONGOING, start_time=timezone.now())
        student = jwt_client(make_user(org, User.Role.STUDENT, route=route))
        body = student.get("/api/v1/trips/").content.decode()
        self.assertNotIn("9999999999", body)
        self.assertNotIn(driver.username, body)
