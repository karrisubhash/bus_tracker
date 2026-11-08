import logging

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.http import JsonResponse

logger = logging.getLogger(__name__)


class HealthCheckMiddleware:
    """``GET /healthz`` for load balancers / uptime monitors.

    Sits first in MIDDLEWARE so probes bypass ALLOWED_HOSTS and HTTPS
    redirects (platform probes often use an internal host over plain HTTP).
    Returns 503 only when the database is unreachable.
    """

    PATHS = {"/healthz", "/healthz/"}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path in self.PATHS:
            return self._check()
        return self.get_response(request)

    def _check(self):
        result = {"status": "ok", "database": "ok"}
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
        except Exception:
            logger.exception("Health check: database unavailable")
            result.update(status="error", database="error")
        if getattr(settings, "REDIS_URL", None):
            try:
                cache.set("healthz", "1", 10)
                result["cache"] = "ok" if cache.get("healthz") == "1" else "degraded"
            except Exception:
                logger.exception("Health check: cache unavailable")
                result["cache"] = "error"
        return JsonResponse(result, status=200 if result["status"] == "ok" else 503)


class ContentSecurityPolicyMiddleware:
    """Strict CSP for the app's own HTML pages (not the Django admin)."""

    def __init__(self, get_response):
        self.get_response = get_response
        img_src = " ".join(["'self'", "data:", "blob:", *settings.CSP_IMG_HOSTS])
        self.policy = "; ".join(
            [
                "default-src 'self'",
                "script-src 'self'",
                "style-src 'self' 'unsafe-inline'",
                f"img-src {img_src}",
                "connect-src 'self' ws: wss:",
                "font-src 'self' data:",
                "manifest-src 'self'",
                "worker-src 'self'",
                "object-src 'none'",
                "frame-ancestors 'none'",
                "base-uri 'self'",
                "form-action 'self'",
            ]
        )
        self.admin_prefix = "/" + settings.ADMIN_URL

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith(self.admin_prefix) or response.has_header("Content-Security-Policy"):
            return response
        if response.get("Content-Type", "").startswith("text/html"):
            response["Content-Security-Policy"] = self.policy
            if not response.has_header("Permissions-Policy"):
                response["Permissions-Policy"] = "geolocation=(self), camera=(), microphone=(), payment=()"
        return response
