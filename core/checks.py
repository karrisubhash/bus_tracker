from django.conf import settings
from django.core.checks import Tags, Warning, register


@register(Tags.security, deploy=True)
def production_readiness(app_configs, **kwargs):
    """Extra checks shown by ``manage.py check --deploy``."""
    issues = []
    if not getattr(settings, "REDIS_URL", None):
        issues.append(
            Warning(
                "REDIS_URL is not set.",
                hint="Without Redis, live updates only reach clients on the same worker process "
                "and login throttling is per-process. Use Redis in production.",
                id="core.W001",
            )
        )
    if "tile.openstreetmap.org" in settings.MAP_TILE_URL:
        issues.append(
            Warning(
                "Using the public OpenStreetMap tile server.",
                hint="OSM's tile policy forbids heavy/commercial use. Set MAP_TILE_URL to a commercial "
                "tile provider (MapTiler, Stadia Maps, Thunderforest, ...).",
                id="core.W002",
            )
        )
    if settings.ADMIN_URL == "admin/":
        issues.append(
            Warning(
                "Django admin is at the default /admin/ URL.",
                hint="Set DJANGO_ADMIN_URL to something less guessable to reduce automated attacks.",
                id="core.W003",
            )
        )
    return issues
