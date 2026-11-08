from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand

from core import services


class Command(BaseCommand):
    help = (
        "Periodic housekeeping. Run every 15 minutes from cron / a scheduled job: "
        "closes abandoned trips, prunes old GPS history, clears expired sessions and tokens."
    )

    def add_arguments(self, parser):
        parser.add_argument("--retention-days", type=int, default=settings.PING_RETENTION_DAYS)
        parser.add_argument("--stale-hours", type=int, default=settings.STALE_TRIP_HOURS)

    def handle(self, *args, **opts):
        closed = services.close_stale_trips(opts["stale_hours"])
        pruned = services.prune_pings(opts["retention_days"])
        call_command("clearsessions", verbosity=0)
        call_command("flushexpiredtokens", verbosity=0)
        self.stdout.write(
            self.style.SUCCESS(f"Closed {closed} stale trip(s); pruned {pruned} location ping(s).")
        )
