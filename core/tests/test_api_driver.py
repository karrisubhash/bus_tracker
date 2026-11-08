from datetime import timedelta

from django.utils import timezone

from core.models import LocationPing, Trip, User

from .factories import BaseTestCase, jwt_client, make_bus, make_org, make_route, make_trip, make_user


class DriverTripFlowTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.org = make_org()
        self.route = make_route(self.org)
        self.bus = make_bus(self.org, self.route)
        self.driver = make_user(self.org, User.Role.DRIVER)
        self.api = jwt_client(self.driver)

    def start(self, **body):
        return self.api.post("/api/v1/driver/trips/start/", body or {"bus_id": self.bus.id}, format="json")

    def test_options_lists_org_buses_and_routes(self):
        other = make_org()
        make_bus(other)
        data = self.api.get("/api/v1/driver/options/").data
        self.assertEqual([b["id"] for b in data["buses"]], [self.bus.id])
        self.assertEqual(data["buses"][0]["default_route_id"], self.route.id)
        self.assertEqual([r["id"] for r in data["routes"]], [self.route.id])

    def test_start_adhoc_trip_uses_bus_default_route(self):
        res = self.start()
        self.assertEqual(res.status_code, 201, res.data)
        trip = Trip.objects.get(pk=res.data["id"])
        self.assertEqual(trip.status, Trip.Status.ONGOING)
        self.assertEqual(trip.route, self.route)
        self.assertEqual(trip.driver, self.driver)
        self.assertEqual(trip.organization, self.org)

    def test_start_requires_route_when_bus_has_none(self):
        bus = make_bus(self.org)
        res = self.start(bus_id=bus.id)
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["code"], "route_not_found")

    def test_cannot_use_bus_from_other_org(self):
        other_bus = make_bus(make_org())
        self.assertEqual(self.start(bus_id=other_bus.id, route_id=self.route.id).status_code, 400)

    def test_bus_already_on_trip_conflicts(self):
        other_driver = make_user(self.org, User.Role.DRIVER)
        self.assertEqual(jwt_client(other_driver).post("/api/v1/driver/trips/start/", {"bus_id": self.bus.id}, format="json").status_code, 201)
        res = self.start()
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["code"], "bus_busy")

    def test_starting_new_trip_closes_drivers_forgotten_trip(self):
        first = self.start().data["id"]
        bus2 = make_bus(self.org, self.route)
        second = self.start(bus_id=bus2.id).data["id"]
        self.assertEqual(Trip.objects.get(pk=first).status, Trip.Status.COMPLETED)
        self.assertEqual(Trip.objects.get(pk=second).status, Trip.Status.ONGOING)

    def test_claim_scheduled_trip_and_idempotency(self):
        trip = make_trip(self.org, bus=self.bus, route=self.route)
        res = self.api.post(f"/api/trips/{trip.id}/claim/", format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.api.post(f"/api/trips/{trip.id}/claim/", format="json").status_code, 200)
        trip.refresh_from_db()
        self.assertEqual(trip.status, Trip.Status.ONGOING)

    def test_claim_trip_assigned_to_someone_else(self):
        other = make_user(self.org, User.Role.DRIVER)
        trip = make_trip(self.org, bus=self.bus, route=self.route, driver=other)
        self.assertEqual(self.api.post(f"/api/v1/trips/{trip.id}/claim/").status_code, 403)

    def test_legacy_claim_reopens_completed_trip_but_v2_start_does_not(self):
        trip = make_trip(self.org, bus=self.bus, route=self.route, driver=self.driver, status=Trip.Status.COMPLETED)
        res = self.start(trip_id=trip.id)
        self.assertEqual(res.status_code, 409)
        self.assertEqual(self.api.post(f"/api/trips/{trip.id}/claim/").status_code, 200)

    def test_trip_in_other_org_is_not_found(self):
        foreign = make_trip(make_org())
        self.assertEqual(self.api.post(f"/api/v1/trips/{foreign.id}/claim/").status_code, 404)

    def test_students_and_admins_cannot_use_driver_endpoints(self):
        for role in (User.Role.STUDENT, User.Role.ADMIN):
            client = jwt_client(make_user(self.org, role))
            self.assertEqual(client.post("/api/v1/driver/trips/start/", {"bus_id": self.bus.id}, format="json").status_code, 403)

    def test_end_report_resolve(self):
        trip_id = self.start().data["id"]
        res = self.api.post(f"/api/v1/trips/{trip_id}/report-issue/", {"issue": "Flat tyre"}, format="json")
        self.assertEqual(res.status_code, 200)
        trip = Trip.objects.get(pk=trip_id)
        self.assertTrue(trip.has_issue)
        self.assertEqual(trip.issue_text, "Flat tyre")
        self.assertEqual(self.api.post(f"/api/v1/trips/{trip_id}/resolve-issue/").status_code, 200)
        trip.refresh_from_db()
        self.assertFalse(trip.has_issue)
        self.assertEqual(trip.issue_text, "Flat tyre")  # kept as history
        self.assertEqual(self.api.post(f"/api/v1/trips/{trip_id}/end/").status_code, 200)
        self.assertEqual(self.api.post(f"/api/v1/trips/{trip_id}/end/").status_code, 200)  # idempotent
        trip.refresh_from_db()
        self.assertEqual(trip.status, Trip.Status.COMPLETED)
        self.assertIsNotNone(trip.end_time)

    def test_driver_trips_listing(self):
        scheduled = make_trip(self.org, bus=self.bus, route=self.route)
        mine = self.start(bus_id=make_bus(self.org, self.route).id).data["id"]
        data = self.api.get("/api/v1/driver/trips/").data
        self.assertEqual(data["ongoing"]["id"], mine)
        self.assertEqual([t["id"] for t in data["scheduled"]], [scheduled.id])


class PingTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.org = make_org()
        self.driver = make_user(self.org, User.Role.DRIVER)
        self.api = jwt_client(self.driver)
        self.trip = make_trip(self.org, driver=self.driver, status=Trip.Status.ONGOING, start_time=timezone.now())
        self.url = f"/api/v1/trips/{self.trip.id}/pings/"

    def test_single_ping_updates_current_location(self):
        res = self.api.post(self.url, {"lat": 17.71, "lon": 83.31}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["accepted"], 1)
        self.trip.refresh_from_db()
        self.assertEqual((self.trip.last_lat, self.trip.last_lon), (17.71, 83.31))
        self.assertIsNotNone(self.trip.last_ping_at)

    def test_legacy_url_accepts_ping(self):
        self.assertEqual(self.api.post(f"/api/trips/{self.trip.id}/pings/", {"lat": 1, "lon": 2}, format="json").status_code, 201)

    def test_batch_ping_with_epoch_ms_timestamps(self):
        now_ms = int(timezone.now().timestamp() * 1000)
        pings = [{"lat": 17.70 + i * 0.001, "lon": 83.30, "recorded_at": now_ms - (5 - i) * 5000} for i in range(5)]
        res = self.api.post(self.url, {"pings": pings}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["accepted"], 5)
        self.assertEqual(LocationPing.objects.filter(trip=self.trip).count(), 5)
        self.trip.refresh_from_db()
        self.assertAlmostEqual(self.trip.last_lat, 17.704)
        self.assertIsNotNone(self.trip.last_speed)  # derived from movement

    def test_invalid_coordinates_rejected(self):
        for body in ({"lat": 91, "lon": 0}, {"lat": 0, "lon": 181}, {"lat": "abc", "lon": 0}, {"lon": 0}, {"lat": "nan", "lon": 0}):
            self.assertEqual(self.api.post(self.url, body, format="json").status_code, 400, body)

    def test_jitter_is_ignored_but_heartbeat_kept(self):
        self.api.post(self.url, {"lat": 17.7, "lon": 83.3}, format="json")
        res = self.api.post(self.url, {"lat": 17.70001, "lon": 83.30001}, format="json")  # ~1.5 m
        self.assertEqual(res.data["accepted"], 0)
        self.assertEqual(LocationPing.objects.filter(trip=self.trip).count(), 1)
        # After the heartbeat interval a stationary bus still records a point.
        Trip.objects.filter(pk=self.trip.pk).update(last_location_at=timezone.now() - timedelta(seconds=120))
        res = self.api.post(self.url, {"lat": 17.70001, "lon": 83.30001}, format="json")
        self.assertEqual(res.data["accepted"], 1)

    def test_gps_teleport_glitch_ignored(self):
        self.api.post(self.url, {"lat": 17.7, "lon": 83.3}, format="json")
        res = self.api.post(self.url, {"lat": 18.7, "lon": 83.3}, format="json")  # 111 km in a second
        self.assertEqual(res.data["accepted"], 0)

    def test_inaccurate_fix_dropped(self):
        res = self.api.post(self.url, {"lat": 17.7, "lon": 83.3, "accuracy": 900}, format="json")
        self.assertEqual(res.data["accepted"], 0)

    def test_ping_for_finished_trip_is_conflict(self):
        Trip.objects.filter(pk=self.trip.pk).update(status=Trip.Status.COMPLETED)
        res = self.api.post(self.url, {"lat": 17.7, "lon": 83.3}, format="json")
        self.assertEqual(res.status_code, 409)

    def test_other_driver_cannot_ping(self):
        other = jwt_client(make_user(self.org, User.Role.DRIVER))
        self.assertEqual(other.post(self.url, {"lat": 17.7, "lon": 83.3}, format="json").status_code, 403)

    def test_batch_size_limit(self):
        pings = [{"lat": 17.7, "lon": 83.3}] * 301
        self.assertEqual(self.api.post(self.url, {"pings": pings}, format="json").status_code, 400)
