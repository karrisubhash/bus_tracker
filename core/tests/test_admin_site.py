from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from core.models import Bus, LocationPing, Organization, Trip, User
from core.roles import COLLEGE_ADMIN_GROUP, ensure_college_admin_group

from .factories import PASSWORD, BaseTestCase, make_bus, make_org, make_route, make_trip, make_user


class CollegeAdminSiteTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        ensure_college_admin_group()
        self.org, self.other = make_org(), make_org()
        self.admin_user = make_user(self.org, User.Role.ADMIN, username="collegeadmin")
        self.client.login(username="collegeadmin", password=PASSWORD)
        self.my_bus = make_bus(self.org)
        self.their_bus = make_bus(self.other)

    def test_college_admin_is_staff_in_group(self):
        self.assertTrue(self.admin_user.is_staff)
        self.assertTrue(self.admin_user.groups.filter(name=COLLEGE_ADMIN_GROUP).exists())

    def test_changelist_only_shows_own_org(self):
        res = self.client.get(reverse("admin:core_bus_changelist"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, self.my_bus.registration_no)
        self.assertNotContains(res, self.their_bus.registration_no)

    def test_cannot_open_other_org_object(self):
        res = self.client.get(reverse("admin:core_bus_change", args=[self.their_bus.pk]))
        self.assertNotEqual(res.status_code, 200)

    def test_create_bus_is_assigned_to_own_org(self):
        res = self.client.post(
            reverse("admin:core_bus_add"),
            {"registration_no": "AP31 NEW 1", "name": "New", "capacity": 40, "is_active": "on"},
        )
        self.assertEqual(res.status_code, 302, res.content[:2000])
        self.assertEqual(Bus.objects.get(registration_no="AP31 NEW 1").organization, self.org)

    def test_duplicate_registration_shows_form_error(self):
        res = self.client.post(
            reverse("admin:core_bus_add"),
            {"registration_no": self.my_bus.registration_no, "capacity": 40, "is_active": "on"},
        )
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "already exists")

    def test_plan_limit_enforced(self):
        Organization.objects.filter(pk=self.org.pk).update(max_buses=1)
        res = self.client.post(reverse("admin:core_bus_add"), {"registration_no": "X1", "capacity": 1, "is_active": "on"})
        self.assertContains(res, "Your plan allows 1 active buses")

    def test_superusers_hidden_from_college_admin(self):
        root = User.objects.create_superuser("root", "root@example.com", PASSWORD, organization=self.org)
        res = self.client.get(reverse("admin:core_user_changelist"))
        self.assertNotContains(res, ">root<")
        self.assertNotEqual(self.client.get(reverse("admin:core_user_change", args=[root.pk])).status_code, 200)
        self.assertNotEqual(self.client.get(reverse("admin:auth_user_password_change", args=[root.pk])).status_code, 200)

    def test_create_driver_via_admin(self):
        res = self.client.post(
            reverse("admin:core_user_add"),
            {"username": "newdriver", "password1": PASSWORD, "password2": PASSWORD, "role": "driver"},
        )
        self.assertEqual(res.status_code, 302, res.content[:3000])
        user = User.objects.get(username="newdriver")
        self.assertEqual(user.organization, self.org)
        self.assertFalse(user.is_staff)

    def test_promoting_to_admin_grants_staff(self):
        res = self.client.post(
            reverse("admin:core_user_add"),
            {"username": "deputy", "password1": PASSWORD, "password2": PASSWORD, "role": "admin"},
        )
        self.assertEqual(res.status_code, 302)
        deputy = User.objects.get(username="deputy")
        self.assertTrue(deputy.is_staff)
        self.assertFalse(deputy.is_superuser)
        self.assertTrue(deputy.groups.filter(name=COLLEGE_ADMIN_GROUP).exists())

    def test_location_pings_hidden_from_college_admin(self):
        self.assertEqual(self.client.get(reverse("admin:core_locationping_changelist")).status_code, 403)

    def test_end_trip_action_and_track_to_path(self):
        driver = make_user(self.org, User.Role.DRIVER)
        route = make_route(self.org)
        trip = make_trip(self.org, route=route, driver=driver, status=Trip.Status.ONGOING, start_time=timezone.now())
        for i in range(5):
            LocationPing.objects.create(trip=trip, lat=17.7 + i * 0.002, lon=83.3)
        url = reverse("admin:core_trip_changelist")
        self.client.post(url, {"action": "use_track_as_route_path", "_selected_action": [trip.pk]})
        route.refresh_from_db()
        self.assertEqual(len(route.path), 5)
        self.client.post(url, {"action": "end_selected_trips", "_selected_action": [trip.pk]})
        trip.refresh_from_db()
        self.assertEqual(trip.status, Trip.Status.COMPLETED)

    def test_csv_import_page(self):
        route = make_route(self.org, name="Route 9")
        csv = b"roll_no,name,route,stop\n21A1,Asha Rao,Route 9,Stop 2\n21A2,Ravi K,route 9,\n"
        upload = SimpleUploadedFile("students.csv", csv, content_type="text/csv")
        res = self.client.post(
            reverse("admin:core_user_import"),
            {"file": upload, "default_password": "Welcome-2026"},
        )
        self.assertEqual(res.status_code, 200)
        asha = User.objects.get(username="21A1")
        self.assertEqual(asha.organization, self.org)
        self.assertEqual(asha.route, route)
        self.assertEqual(asha.stop.name, "Stop 2")
        self.assertEqual(asha.first_name, "Asha")
        self.assertTrue(asha.must_change_password)
        self.assertTrue(asha.check_password("Welcome-2026"))

    def test_org_settings_editable_but_not_plan(self):
        url = reverse("admin:core_organization_change", args=[self.org.pk])
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:core_organization_change", args=[self.other.pk])).status_code, 302)


class SuperuserAdminTests(BaseTestCase):
    def test_superuser_sees_everything(self):
        User.objects.create_superuser("root", "r@example.com", PASSWORD)
        self.client.login(username="root", password=PASSWORD)
        a, b = make_bus(make_org()), make_bus(make_org())
        res = self.client.get(reverse("admin:core_bus_changelist"))
        self.assertContains(res, a.registration_no)
        self.assertContains(res, b.registration_no)

    def test_group_has_permissions(self):
        group = ensure_college_admin_group()
        self.assertTrue(group.permissions.filter(codename="add_bus").exists())
        self.assertFalse(group.permissions.filter(codename="add_organization").exists())
        self.assertEqual(Group.objects.filter(name=COLLEGE_ADMIN_GROUP).count(), 1)


class AdminLeakRegressionTests(BaseTestCase):
    """Things a college admin must never see from another college."""

    def setUp(self):
        super().setUp()
        ensure_college_admin_group()
        self.org, self.other = make_org(), make_org()
        make_user(self.org, User.Role.ADMIN, username="adminA")
        self.client.login(username="adminA", password=PASSWORD)
        self.secret_route = make_route(self.other, name="Competitor Secret Route")
        make_user(self.other, User.Role.STUDENT, route=self.secret_route)
        make_trip(self.other, route=self.secret_route)

    def test_route_filter_does_not_list_other_colleges_routes(self):
        for url in (reverse("admin:core_user_changelist"), reverse("admin:core_trip_changelist")):
            self.assertNotContains(self.client.get(url), "Competitor Secret Route", msg_prefix=url)

    def test_platform_superuser_without_org_is_not_logged_out_by_dashboard_link(self):
        self.client.logout()
        User.objects.create_superuser("owner", "o@example.com", PASSWORD)
        self.client.login(username="owner", password=PASSWORD)
        res = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(res.status_code, 302)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 200)  # still signed in
