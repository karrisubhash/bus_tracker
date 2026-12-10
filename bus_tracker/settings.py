"""
Django settings for the bus tracker platform.

All deployment-specific values come from environment variables (12-factor).
See ``.env.example`` for the full list. For local development create a
``.env`` file next to ``manage.py`` with ``DJANGO_DEBUG=1``.
"""

import os
import re
import sys
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlparse

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


# --------------------------------------------------------------------------
# Environment helpers
# --------------------------------------------------------------------------


def _load_dotenv(path):
    """Minimal .env loader (KEY=VALUE lines). Real env vars always win."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] in "'\"" and value[-1] == value[0]:
            value = value[1:-1]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()  # inline comment
        os.environ.setdefault(key, value)


_load_dotenv(BASE_DIR / ".env")


def env(name, default=None):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name, default):
    value = os.environ.get(name)
    return default if value in (None, "") else int(value)


def env_list(name, default=""):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"


# --------------------------------------------------------------------------
# Core security
# --------------------------------------------------------------------------

DEBUG = env_bool("DJANGO_DEBUG", False)

SECRET_KEY = env("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if DEBUG or TESTING:
        SECRET_KEY = "dev-only-insecure-secret-key-change-me"
    else:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is off.")

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

# Render (and similar PaaS) expose the public hostname automatically.
_render_host = env("RENDER_EXTERNAL_HOSTNAME")
if _render_host:
    ALLOWED_HOSTS.append(_render_host)
    CSRF_TRUSTED_ORIGINS.append(f"https://{_render_host}")

if not ALLOWED_HOSTS:
    if DEBUG or TESTING:
        ALLOWED_HOSTS = ["*"]
    else:
        raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS must be set when DJANGO_DEBUG is off.")

PRODUCT_NAME = env("PRODUCT_NAME", "College Bus Tracker")
SUPPORT_EMAIL = env("SUPPORT_EMAIL", "")


# --------------------------------------------------------------------------
# Applications
# --------------------------------------------------------------------------

INSTALLED_APPS = [
    "jazzmin",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third-party
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "channels",
    # Local
    "core",
]

MIDDLEWARE = [
    # Health check runs first so load-balancer probes skip host/SSL checks.
    "core.middleware.HealthCheckMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.middleware.ContentSecurityPolicyMiddleware",
]

ROOT_URLCONF = "bus_tracker.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.app_context",
            ],
        },
    },
]

WSGI_APPLICATION = "bus_tracker.wsgi.application"
ASGI_APPLICATION = "bus_tracker.asgi.application"


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------

DATABASE_URL = env("DATABASE_URL")
if DATABASE_URL:
    _db = dj_database_url.parse(
        DATABASE_URL,
        conn_max_age=env_int("DB_CONN_MAX_AGE", 0),
        conn_health_checks=True,
    )
    if _db["ENGINE"] == "django.db.backends.postgresql":
        _db.setdefault("OPTIONS", {})
        if env_bool("DB_SSL_REQUIRE", True):
            _db["OPTIONS"]["sslmode"] = "require"
        # psycopg3 connection pool (Django >= 5.1). Requires CONN_MAX_AGE = 0.
        if env_bool("DB_POOL", True) and not TESTING:
            _db["CONN_MAX_AGE"] = 0
            _db["OPTIONS"]["pool"] = {
                "min_size": env_int("DB_POOL_MIN_SIZE", 1),
                "max_size": env_int("DB_POOL_MAX_SIZE", 10),
                "timeout": env_int("DB_POOL_TIMEOUT", 10),
            }
        if env_bool("DB_DISABLE_SERVER_SIDE_CURSORS", False):  # needed behind PgBouncer (transaction mode)
            _db["DISABLE_SERVER_SIDE_CURSORS"] = True
    DATABASES = {"default": _db}
elif DEBUG or TESTING:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}}
else:
    raise ImproperlyConfigured("DATABASE_URL must be set when DJANGO_DEBUG is off.")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# --------------------------------------------------------------------------
# Cache, channel layer, sessions
# --------------------------------------------------------------------------

REDIS_URL = env("REDIS_URL")
if REDIS_URL and not TESTING:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
            "KEY_PREFIX": "bt",
            "TIMEOUT": 300,
        }
    }
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {
                "hosts": [REDIS_URL],
                "prefix": "bt",
                "capacity": env_int("CHANNEL_CAPACITY", 1000),
                "expiry": 30,
                "group_expiry": 86400,
            },
        }
    }
    SESSION_ENGINE = "django.contrib.sessions.backends.cached_db"
else:
    # Single-process fallback (local development / tests). A system check
    # warns if this is used in production.
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}


# --------------------------------------------------------------------------
# Authentication
# --------------------------------------------------------------------------

AUTH_USER_MODEL = "core.User"
AUTHENTICATION_BACKENDS = ["core.backends.OrgAwareModelBackend"]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

if TESTING:  # fast hashing keeps the test suite quick; never used outside tests
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "login"

# Brute-force protection (failed attempts within the window).
LOGIN_FAILURE_LIMIT_PER_USER = env_int("LOGIN_FAILURE_LIMIT_PER_USER", 10)
LOGIN_FAILURE_LIMIT_PER_IP = env_int("LOGIN_FAILURE_LIMIT_PER_IP", 100)
LOGIN_FAILURE_WINDOW_SECONDS = env_int("LOGIN_FAILURE_WINDOW_SECONDS", 15 * 60)

# Number of reverse proxies in front of the app (Render = 1). Used to read
# the real client IP from X-Forwarded-For for rate limiting.
NUM_PROXIES = env_int("NUM_PROXIES", 1 if _render_host else 0)

SESSION_COOKIE_AGE = env_int("SESSION_COOKIE_AGE", 60 * 60 * 24 * 30)  # 30 days for students
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"


# --------------------------------------------------------------------------
# HTTPS / security headers
# --------------------------------------------------------------------------

SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", not TESTING)
    SECURE_REDIRECT_EXEMPT = [r"^healthz/?$"]
    SESSION_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", True)
    CSRF_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", True)
    SECURE_HSTS_SECONDS = env_int("DJANGO_HSTS_SECONDS", 60 * 60 * 24 * 30)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("DJANGO_HSTS_INCLUDE_SUBDOMAINS", False)
    SECURE_HSTS_PRELOAD = False

ADMIN_URL = env("DJANGO_ADMIN_URL", "admin/").strip("/") + "/"


# --------------------------------------------------------------------------
# Internationalisation
# --------------------------------------------------------------------------

LANGUAGE_CODE = "en-us"
TIME_ZONE = env("TIME_ZONE", "Asia/Kolkata")
USE_I18N = True
USE_TZ = True


# --------------------------------------------------------------------------
# Static files
# --------------------------------------------------------------------------

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG or TESTING
            else "bus_tracker.staticstorage.ForgivingManifestStaticFilesStorage"
        )
    },
}
WHITENOISE_MAX_AGE = 60 * 60 * 24 * 365 if not DEBUG else 0


# --------------------------------------------------------------------------
# REST framework & JWT (driver app / integrations)
# --------------------------------------------------------------------------

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "core.authentication.OrgJWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "DEFAULT_RENDERER_CLASSES": (
        ("rest_framework.renderers.JSONRenderer", "rest_framework.renderers.BrowsableAPIRenderer")
        if DEBUG
        else ("rest_framework.renderers.JSONRenderer",)
    ),
    "DEFAULT_THROTTLE_CLASSES": ("rest_framework.throttling.UserRateThrottle",),
    "DEFAULT_THROTTLE_RATES": {
        "user": env("THROTTLE_USER_RATE", "600/min"),
        "pings": env("THROTTLE_PINGS_RATE", "120/min"),
    },
    "NUM_PROXIES": NUM_PROXIES,
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env_int("JWT_ACCESS_MINUTES", 120)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env_int("JWT_REFRESH_DAYS", 30)),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
}


# --------------------------------------------------------------------------
# Tracking behaviour
# --------------------------------------------------------------------------

PING_MIN_DISTANCE_M = float(env("PING_MIN_DISTANCE_M", "5"))  # ignore jitter below this...
PING_HEARTBEAT_SECONDS = env_int("PING_HEARTBEAT_SECONDS", 60)  # ...unless this long since last stored point
PING_MAX_ACCURACY_M = float(env("PING_MAX_ACCURACY_M", "150"))  # drop very inaccurate fixes
PING_MAX_BATCH = env_int("PING_MAX_BATCH", 300)
PING_RETENTION_DAYS = env_int("PING_RETENTION_DAYS", 30)
STALE_TRIP_HOURS = env_int("STALE_TRIP_HOURS", 4)
BUS_STALE_SECONDS = env_int("BUS_STALE_SECONDS", 120)  # map shows "signal lost" after this


# --------------------------------------------------------------------------
# Maps (OpenStreetMap's public tiles are NOT for commercial/heavy use:
# set MAP_TILE_URL to a provider such as MapTiler, Stadia or Thunderforest)
# --------------------------------------------------------------------------

MAP_TILE_URL = env("MAP_TILE_URL", "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
MAP_TILE_ATTRIBUTION = env(
    "MAP_TILE_ATTRIBUTION",
    '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
)
MAP_MAX_ZOOM = env_int("MAP_MAX_ZOOM", 19)
MAP_DEFAULT_CENTER = [float(v) for v in env_list("MAP_DEFAULT_CENTER", "20.5937,78.9629")][:2]


def _tile_host(url):
    parsed = urlparse(url.replace("{s}", "*"))
    return f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""


CSP_IMG_HOSTS = [h for h in [_tile_host(MAP_TILE_URL)] + env_list("CSP_EXTRA_IMG_HOSTS") if h]


# --------------------------------------------------------------------------
# Jazzmin (admin theme)
# --------------------------------------------------------------------------

JAZZMIN_SETTINGS = {
    "site_title": f"{PRODUCT_NAME} Admin",
    "site_header": PRODUCT_NAME,
    "site_brand": PRODUCT_NAME,
    "welcome_sign": f"Sign in to manage {PRODUCT_NAME}",
    "copyright": env("COPYRIGHT_HOLDER", PRODUCT_NAME),
    "search_model": ["core.User", "core.Trip", "core.Bus"],
    "topmenu_links": [
        {"name": "Dashboard", "url": "/admin-panel/", "new_window": False},
        {"name": "Live map", "url": "/admin-panel/live/", "new_window": False},
    ],
    "order_with_respect_to": ["core.Trip", "core.Bus", "core.Route", "core.User", "core.Organization"],
    "icons": {
        "core.Organization": "fas fa-university",
        "core.Bus": "fas fa-bus",
        "core.Route": "fas fa-route",
        "core.Stop": "fas fa-map-marker-alt",
        "core.Trip": "fas fa-road",
        "core.User": "fas fa-user",
        "core.LocationPing": "fas fa-satellite-dish",
        "auth.Group": "fas fa-users",
    },
    "hide_apps": ["token_blacklist"],
    # Stops are edited inline under their route: keep them on the same page, not in a tab.
    "changeform_format_overrides": {"core.route": "single", "core.organization": "single"},
}


# --------------------------------------------------------------------------
# Logging (stdout, picked up by the platform's log collector)
# --------------------------------------------------------------------------

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "default": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "default"},
    },
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
    "loggers": {
        "django.request": {"level": "WARNING"},
        "django.security.DisallowedHost": {"level": "ERROR"},
    },
}


# --------------------------------------------------------------------------
# Error tracking (optional)
# --------------------------------------------------------------------------

SENTRY_DSN = env("SENTRY_DSN")
if SENTRY_DSN and not TESTING:
    import sentry_sdk

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        environment=env("SENTRY_ENVIRONMENT", "production"),
        traces_sample_rate=float(env("SENTRY_TRACES_SAMPLE_RATE", "0")),
        send_default_pii=False,
    )
