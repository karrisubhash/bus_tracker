from asgiref.sync import sync_to_async
from channels.routing import URLRouter
from channels.security.websocket import AllowedHostsOriginValidator
from channels.testing import WebsocketCommunicator
from django.core.cache import cache
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework_simplejwt.tokens import RefreshToken

from bus_tracker.asgi import application
from core import services
from core.models import Trip, User
from core.routing import websocket_urlpatterns
from core.ws_auth import LiveAuthMiddlewareStack

from .factories import make_org, make_route, make_trip, make_user

ORIGIN = [(b"origin", b"http://testserver"), (b"host", b"testserver")]


def _token(user):
    return str(RefreshToken.for_user(user).access_token)


class LiveSocketTests(TransactionTestCase):
    def setUp(self):
        cache.clear()
        self.org = make_org()
        self.route = make_route(self.org)
        self.other_route = make_route(self.org)
        self.driver = make_user(self.org, User.Role.DRIVER)
        self.trip = make_trip(self.org, route=self.route, driver=self.driver, status=Trip.Status.ONGOING, start_time=timezone.now())
        self.admin = make_user(self.org, User.Role.ADMIN)
        self.student = make_user(self.org, User.Role.STUDENT, route=self.route)
        self.other_student = make_user(self.org, User.Role.STUDENT, route=self.other_route)
        self.foreign_admin = make_user(make_org(), User.Role.ADMIN)

    async def _connect(self, user=None, path="/ws/live/"):
        url = path + (f"?token={await sync_to_async(_token)(user)}" if user else "")
        comm = WebsocketCommunicator(application, url, headers=ORIGIN)
        connected, code = await comm.connect()
        return comm, connected

    async def test_anonymous_is_closed_with_4401(self):
        comm, connected = await self._connect()
        self.assertTrue(connected)
        msg = await comm.receive_output()
        self.assertEqual(msg["type"], "websocket.close")
        self.assertEqual(msg["code"], 4401)

    async def test_driver_is_refused(self):
        comm, _ = await self._connect(self.driver)
        msg = await comm.receive_output()
        self.assertEqual(msg["code"], 4403)

    async def test_bad_origin_rejected(self):
        # The validator snapshots ALLOWED_HOSTS when built, so build it under the override
        # exactly as bus_tracker/asgi.py does in production.
        with self.settings(ALLOWED_HOSTS=["testserver"]):
            app = AllowedHostsOriginValidator(LiveAuthMiddlewareStack(URLRouter(websocket_urlpatterns)))
        evil = WebsocketCommunicator(app, "/ws/live/", headers=[(b"origin", b"http://evil.example")])
        connected, _ = await evil.connect()
        self.assertFalse(connected)
        good = WebsocketCommunicator(app, "/ws/live/", headers=ORIGIN)
        connected, _ = await good.connect()
        self.assertTrue(connected)
        await good.disconnect()

    async def test_admin_gets_snapshot_and_live_updates(self):
        comm, _ = await self._connect(self.admin)
        snapshot = await comm.receive_json_from()
        self.assertEqual(snapshot["type"], "snapshot")
        self.assertEqual([b["trip_id"] for b in snapshot["buses"]], [self.trip.id])

        await sync_to_async(services.record_pings)(self.trip.id, self.driver, [{"lat": 17.75, "lon": 83.35}])
        event = await comm.receive_json_from(timeout=2)
        self.assertEqual(event["type"], "bus_location")
        self.assertEqual(event["trip_id"], self.trip.id)
        self.assertEqual(event["lat"], 17.75)
        await comm.disconnect()

    async def test_routing_isolation(self):
        student, _ = await self._connect(self.student)
        other, _ = await self._connect(self.other_student)
        foreign, _ = await self._connect(self.foreign_admin, path="/ws/bus/")  # legacy path works too
        self.assertEqual(len((await student.receive_json_from())["buses"]), 1)
        self.assertEqual((await other.receive_json_from())["buses"], [])
        self.assertEqual((await foreign.receive_json_from())["buses"], [])

        await sync_to_async(services.report_issue)(self.trip.id, self.driver, "Breakdown")
        event = await student.receive_json_from(timeout=2)
        self.assertEqual(event["type"], "issue_reported")
        self.assertEqual(event["issue_text"], "Breakdown")
        self.assertTrue(await other.receive_nothing(timeout=0.3))
        self.assertTrue(await foreign.receive_nothing(timeout=0.3))
        for comm in (student, other, foreign):
            await comm.disconnect()

    async def test_heartbeat(self):
        comm, _ = await self._connect(self.student)
        await comm.receive_json_from()
        await comm.send_json_to({"type": "ping"})
        self.assertEqual((await comm.receive_json_from())["type"], "pong")
        await comm.disconnect()

    async def test_student_stream_hides_driver_login_but_admin_sees_it(self):
        admin, _ = await self._connect(self.admin)
        student, _ = await self._connect(self.student)
        self.assertEqual((await admin.receive_json_from())["buses"][0]["driver"], self.driver.username)
        self.assertEqual((await student.receive_json_from())["buses"][0]["driver"], "")
        await sync_to_async(services.record_pings)(self.trip.id, self.driver, [{"lat": 17.75, "lon": 83.35}])
        self.assertEqual((await admin.receive_json_from(timeout=2))["driver"], self.driver.username)
        self.assertEqual((await student.receive_json_from(timeout=2))["driver"], "")
        await admin.disconnect()
        await student.disconnect()
