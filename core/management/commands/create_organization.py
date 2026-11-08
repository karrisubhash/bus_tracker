import secrets

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.text import slugify

from core.models import Organization, User
from core.roles import sync_staff_access


class Command(BaseCommand):
    help = "Onboard a new college: creates the organization and its first college-admin account."

    def add_arguments(self, parser):
        parser.add_argument("--name", required=True, help="College name")
        parser.add_argument("--slug", help="Short code (default: derived from name)")
        parser.add_argument("--campus-lat", type=float)
        parser.add_argument("--campus-lon", type=float)
        parser.add_argument("--max-buses", type=int, help="Plan limit on active buses")
        parser.add_argument("--admin-username", required=True)
        parser.add_argument("--admin-email", default="")
        parser.add_argument("--admin-password", help="Default: a random password is generated and printed")

    @transaction.atomic
    def handle(self, *args, **o):
        slug = o["slug"] or slugify(o["name"])[:50]
        if Organization.objects.filter(slug=slug).exists():
            raise CommandError(f"Organization with slug '{slug}' already exists.")
        if User.objects.filter(username__iexact=o["admin_username"]).exists():
            raise CommandError(f"Username '{o['admin_username']}' is taken.")
        if (o["campus_lat"] is None) != (o["campus_lon"] is None):
            raise CommandError("Give both --campus-lat and --campus-lon, or neither.")

        org = Organization.objects.create(
            name=o["name"],
            slug=slug,
            campus_lat=o["campus_lat"],
            campus_lon=o["campus_lon"],
            max_buses=o["max_buses"],
        )
        password = o["admin_password"] or secrets.token_urlsafe(12)
        admin = User.objects.create_user(
            username=o["admin_username"],
            email=o["admin_email"],
            password=password,
            organization=org,
            role=User.Role.ADMIN,
            must_change_password=not o["admin_password"],
        )
        sync_staff_access(admin)

        self.stdout.write(self.style.SUCCESS(f"Created organization '{org.name}' (slug: {org.slug})."))
        self.stdout.write(f"College admin: {admin.username}")
        if not o["admin_password"]:
            self.stdout.write(f"Temporary password: {password}  (they'll be asked to change it)")
