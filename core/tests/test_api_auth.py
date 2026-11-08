from django.test import override_settings
from rest_framework.test import APIClient

from core.models import User

from .factories import PASSWORD, BaseTestCase, jwt_client, make_org, make_user


class LoginApiTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.org = make_org(name="Alpha College")
        self.driver = make_user(self.org, User.Role.DRIVER, username="drv")
        self.client = APIClient()

    def login(self, username="drv", password=PASSWORD, prefix="/api/v1/"):
        return self.client.post(f"{prefix}token/", {"username": username, "password": password}, format="json")

    def test_login_returns_tokens_and_profile(self):
        res = self.login()
        self.assertEqual(res.status_code, 200)
        self.assertIn("access", res.data)
        self.assertIn("refresh", res.data)
        self.assertEqual(res.data["user"]["role"], "driver")
        self.assertEqual(res.data["user"]["organization"]["name"], "Alpha College")

    def test_legacy_url_still_works(self):
        self.assertEqual(self.login(prefix="/api/").status_code, 200)

    def test_wrong_password(self):
        self.assertEqual(self.login(password="nope").status_code, 401)

    def test_inactive_org_cannot_login(self):
        self.org.is_active = False
        self.org.save()
        self.assertEqual(self.login().status_code, 401)

    def test_inactive_org_token_rejected(self):
        client = jwt_client(self.driver)
        self.assertEqual(client.get("/api/v1/me/").status_code, 200)
        self.org.is_active = False
        self.org.save()
        self.assertEqual(client.get("/api/v1/me/").status_code, 401)

    @override_settings(LOGIN_FAILURE_LIMIT_PER_USER=3)
    def test_lockout_after_repeated_failures(self):
        for _ in range(3):
            self.assertEqual(self.login(password="bad").status_code, 401)
        res = self.login()  # even the right password is refused while locked
        self.assertEqual(res.status_code, 429)
        self.assertEqual(res.data["code"], "locked_out")

    def test_refresh_rotates_and_logout_blacklists(self):
        tokens = self.login().data
        res = self.client.post("/api/v1/token/refresh/", {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(res.status_code, 200)
        new_refresh = res.data["refresh"]
        # Old refresh token is blacklisted after rotation.
        again = self.client.post("/api/v1/token/refresh/", {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(again.status_code, 401)
        self.assertEqual(self.client.post("/api/v1/token/logout/", {"refresh": new_refresh}, format="json").status_code, 200)
        after = self.client.post("/api/v1/token/refresh/", {"refresh": new_refresh}, format="json")
        self.assertEqual(after.status_code, 401)

    def test_unauthenticated_requests_are_rejected(self):
        for url in ("/api/v1/me/", "/api/v1/admin/live-locations/", "/api/v1/trips/1/route-path/", "/api/v1/admin/trips/"):
            self.assertEqual(self.client.get(url).status_code, 401, url)

    def test_me_for_student_includes_route_and_stop(self):
        from .factories import make_route

        route = make_route(self.org)
        student = make_user(self.org, User.Role.STUDENT, route=route, stop=route.stops.first())
        data = jwt_client(student).get("/api/v1/me/").data
        self.assertEqual(data["route"]["id"], route.id)
        self.assertEqual(data["stop"]["name"], "Stop 1")
