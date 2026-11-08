from core.importers import import_users
from core.models import User

from .factories import BaseTestCase, make_org, make_route, make_user


class ImporterTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.org = make_org()
        self.route = make_route(self.org, name="North")

    def run_import(self, csv, **kw):
        kw.setdefault("default_password", "Welcome-2026")
        return import_users(self.org, csv.encode("utf-8-sig"), **kw)

    def test_happy_path_with_bom_and_aliases(self):
        result = self.run_import("Roll No,Full Name,Mobile,Route Name,Boarding Point,Role\nA1,Asha Rao,999,North,Stop 1,\nD1,Ram,888,,,driver\n")
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.created, 2)
        a1 = User.objects.get(username="A1")
        self.assertEqual((a1.first_name, a1.last_name, a1.phone, a1.role), ("Asha", "Rao", "999", "student"))
        self.assertEqual(a1.stop.name, "Stop 1")
        self.assertEqual(User.objects.get(username="D1").role, "driver")

    def test_all_or_nothing_on_errors(self):
        result = self.run_import("username,route,stop,role,email\nok1,North,,,\nbad1,Nowhere,,,\nbad2,North,Ghost,,\nbad3,,,admin,\nbad4,,,,not-an-email\n")
        self.assertFalse(result.ok)
        lines = {line for line, _ in result.errors}
        self.assertEqual(lines, {3, 4, 5, 6})
        self.assertFalse(User.objects.filter(username="ok1").exists())

    def test_duplicates_in_file_and_across_orgs(self):
        make_user(make_org(), username="taken")
        result = self.run_import("username\ndup\nDUP\ntaken\n")
        messages = " ".join(m for _, m in result.errors)
        self.assertIn("duplicate username in file", messages)
        self.assertIn("already taken", messages)

    def test_case_insensitive_clash_with_existing(self):
        make_user(make_org(), username="CaseUser")
        result = self.run_import("username\ncaseuser\n")
        self.assertFalse(result.ok)

    def test_update_existing(self):
        make_user(self.org, username="S1", first_name="Old")
        self.assertFalse(self.run_import("username,first_name,route\nS1,New,North\n").ok)
        result = self.run_import("username,first_name,route\nS1,New,North\n", update_existing=True)
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.updated, 1)
        s1 = User.objects.get(username="S1")
        self.assertEqual((s1.first_name, s1.route), ("New", self.route))

    def test_cannot_overwrite_admin_accounts(self):
        make_user(self.org, User.Role.ADMIN, username="boss")
        result = self.run_import("username,first_name\nboss,Hacker\n", update_existing=True)
        self.assertFalse(result.ok)

    def test_requires_password_source(self):
        result = self.run_import("username\nnopass\n", default_password=None)
        self.assertFalse(result.ok)
        result = self.run_import("username,password\nwithpass,Secret-123\n", default_password=None)
        self.assertTrue(result.ok, result.errors)
        self.assertTrue(User.objects.get(username="withpass").check_password("Secret-123"))

    def test_dry_run_saves_nothing(self):
        result = self.run_import("username\nghost\n", dry_run=True)
        self.assertTrue(result.ok)
        self.assertEqual(result.created, 1)
        self.assertFalse(User.objects.filter(username="ghost").exists())

    def test_missing_username_column(self):
        self.assertFalse(self.run_import("name\nAsha\n").ok)
