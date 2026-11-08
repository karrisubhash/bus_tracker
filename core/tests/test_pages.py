import json

from django.test import override_settings
from django.urls import reverse

from core.models import User

from .factories import PASSWORD, BaseTestCase, make_org, make_route, make_user


class PageTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.org = make_org(name="Beta College")
        self.route = make_route(self.org)
        self.student = make_user(self.org, User.Role.STUDENT, username="stud", route=self.route, stop=self.route.stops.first())
        self.admin = make_user(self.org, User.Role.ADMIN, username="adm")
        self.driver = make_user(self.org, User.Role.DRIVER, username="drv")

    def login(self, username):
        return self.client.post(reverse("login"), {"username": username, "password": PASSWORD})

    def test_login_page_renders_with_csp(self):
        res = self.client.get(reverse("login"))
        self.assertEqual(res.status_code, 200)
        self.assertIn("script-src 'self'", res["Content-Security-Policy"])
        self.assertEqual(res["X-Frame-Options"], "DENY")

    def test_role_based_redirects(self):
        for username, target in (("stud", "student_live"), ("adm", "admin_dashboard"), ("drv", "driver_web")):
            self.client.logout()
            res = self.login(username)
            self.assertRedirects(res, reverse(target), fetch_redirect_response=False)

    def test_student_page_has_config(self):
        self.login("stud")
        res = self.client.get(reverse("student_live"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "Beta College")
        config = json.loads(res.content.decode().split('id="page-config" type="application/json">')[1].split("</script>")[0])
        self.assertEqual(config["route"]["id"], self.route.id)
        self.assertEqual(config["stop"]["name"], "Stop 1")
        self.assertEqual(config["org"]["campus"]["lat"], 17.9)

    def test_pages_require_role(self):
        self.login("stud")
        self.assertRedirects(self.client.get(reverse("admin_live")), reverse("student_live"), fetch_redirect_response=False)
        self.client.logout()
        res = self.client.get(reverse("admin_dashboard"))
        self.assertTrue(res["Location"].startswith(reverse("login")))

    def test_admin_pages_render(self):
        self.login("adm")
        for name in ("admin_dashboard", "admin_live", "admin_trips_page"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_driver_page_renders(self):
        self.login("drv")
        self.assertEqual(self.client.get(reverse("driver_web")).status_code, 200)

    def test_must_change_password_flow(self):
        User.objects.filter(pk=self.student.pk).update(must_change_password=True)
        self.login("stud")
        self.assertRedirects(self.client.get(reverse("student_live")), reverse("password_change"), fetch_redirect_response=False)
        res = self.client.post(
            reverse("password_change"),
            {"old_password": PASSWORD, "new_password1": "Brand-new-pass-77", "new_password2": "Brand-new-pass-77"},
        )
        self.assertEqual(res.status_code, 302)
        self.student.refresh_from_db()
        self.assertFalse(self.student.must_change_password)

    def test_inactive_org_logged_out(self):
        self.login("stud")
        self.org.is_active = False
        self.org.save()
        res = self.client.get(reverse("student_live"))
        self.assertTrue(res["Location"].startswith(reverse("login")))

    @override_settings(LOGIN_FAILURE_LIMIT_PER_USER=2)
    def test_web_login_lockout(self):
        for _ in range(2):
            self.client.post(reverse("login"), {"username": "stud", "password": "wrong"})
        res = self.login("stud")
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "Too many failed sign-in attempts")

    def test_legacy_urls_redirect(self):
        self.assertRedirects(self.client.get("/student-login/"), reverse("login"), status_code=301, fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/admin-panel/table/"), reverse("admin_trips_page"), status_code=301, fetch_redirect_response=False)

    def test_pwa_endpoints(self):
        manifest = self.client.get(reverse("manifest"))
        self.assertEqual(manifest.status_code, 200)
        self.assertEqual(manifest.json()["display"], "standalone")
        sw = self.client.get(reverse("service_worker"))
        self.assertEqual(sw["Content-Type"], "application/javascript")
        self.assertContains(sw, "/offline/")

    def test_healthz(self):
        res = self.client.get("/healthz", HTTP_HOST="internal-probe")  # bypasses ALLOWED_HOSTS
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["database"], "ok")
