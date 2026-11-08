from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from core.importers import import_users
from core.models import Organization


class Command(BaseCommand):
    help = "Import students/drivers from a CSV file (same format as the admin import page)."

    def add_arguments(self, parser):
        parser.add_argument("org", help="Organization slug")
        parser.add_argument("csv_path")
        parser.add_argument("--default-password", help="Password for rows without one")
        parser.add_argument("--update-existing", action="store_true")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **o):
        org = Organization.objects.filter(slug=o["org"]).first()
        if org is None:
            raise CommandError(f"No organization with slug '{o['org']}'.")
        path = Path(o["csv_path"])
        if not path.exists():
            raise CommandError(f"File not found: {path}")
        result = import_users(
            org,
            path.read_bytes(),
            default_password=o["default_password"],
            update_existing=o["update_existing"],
            dry_run=o["dry_run"],
        )
        if not result.ok:
            for line, message in result.errors:
                self.stderr.write(f"line {line}: {message}")
            raise CommandError(f"{len(result.errors)} error(s); nothing imported.")
        verb = "Would create" if result.dry_run else "Created"
        self.stdout.write(self.style.SUCCESS(f"{verb} {result.created}, updated {result.updated}."))
