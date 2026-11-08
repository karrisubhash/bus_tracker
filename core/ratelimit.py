"""Failed-login throttling shared by the web login, Django admin and the JWT API.

Only *failures* are counted, so a whole class signing in from the same
campus Wi-Fi (one public IP) is not blocked.
"""

import hashlib

from django.conf import settings
from django.core.cache import cache


def client_ip(request):
    """Best-effort client IP honouring ``settings.NUM_PROXIES`` trusted proxies."""
    if request is None:
        return "unknown"
    meta = getattr(request, "META", {})
    remote = meta.get("REMOTE_ADDR", "") or "unknown"
    num_proxies = getattr(settings, "NUM_PROXIES", 0)
    xff = meta.get("HTTP_X_FORWARDED_FOR")
    if num_proxies and xff:
        parts = [p.strip() for p in xff.split(",") if p.strip()]
        if parts:
            return parts[-min(num_proxies, len(parts))]
    return remote


def _key(kind, value):
    digest = hashlib.sha256(str(value).lower().encode()).hexdigest()[:32]
    return f"login-fail:{kind}:{digest}"


def _keys(request, username):
    keys = [(_key("ip", client_ip(request)), settings.LOGIN_FAILURE_LIMIT_PER_IP)]
    if username:
        keys.append((_key("user", username), settings.LOGIN_FAILURE_LIMIT_PER_USER))
    return keys


def is_locked_out(request, username):
    return any((cache.get(key) or 0) >= limit for key, limit in _keys(request, username))


def register_failure(request, username):
    window = settings.LOGIN_FAILURE_WINDOW_SECONDS
    for key, _limit in _keys(request, username):
        if cache.add(key, 1, window):
            continue
        try:
            cache.incr(key)
        except ValueError:  # expired between add() and incr()
            cache.set(key, 1, window)


def reset(request, username):
    if username:
        cache.delete(_key("user", username))


LOCKOUT_MESSAGE = "Too many failed sign-in attempts. Please wait 15 minutes and try again."
