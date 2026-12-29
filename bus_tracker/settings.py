"""
Django settings for bus_tracker project.
"""

from pathlib import Path
from datetime import timedelta
import os
import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent

# =====================================================
# SECURITY
# =====================================================

from django.core.management.utils import get_random_secret_key

# Set DJANGO_SECRET_KEY in the host's environment (Render -> Environment).
# Without it a random key is generated at start-up, so sessions and JWTs reset on every restart.
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or get_random_secret_key()

DEBUG = False

ALLOWED_HOSTS = [
    "college-bus-tracking-vzgh.onrender.com",
]

CSRF_TRUSTED_ORIGINS = [
    "https://college-bus-tracking-vzgh.onrender.com",
]

# =====================================================
# APPLICATIONS
# =====================================================

INSTALLED_APPS = [
    'jazzmin',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    # Third-party
    'rest_framework',
    'rest_framework_simplejwt',
    'channels',

    # Your app
    'core',
    
]
JAZZMIN_SETTINGS = {
    "site_title": "Bus Tracker Admin",
    "site_header": "🚌 Bus Management System",
    "site_brand": "BusTracker",
    "welcome_sign": "Welcome to Bus Tracker Administration",
    "copyright": "Subhash Bus Tracker",
    "search_model": ["core.Trip", "core.User", "core.Bus"],

    "icons": {
        "core.Bus": "fas fa-bus",
        "core.Trip": "fas fa-route",
        "core.User": "fas fa-user",
    },
}

# =====================================================
# MIDDLEWARE
# =====================================================

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]


# =====================================================
# URL & TEMPLATES
# =====================================================

ROOT_URLCONF = 'bus_tracker.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'bus_tracker.wsgi.application'
ASGI_APPLICATION = 'bus_tracker.asgi.application'


# =====================================================
# DATABASE
# =====================================================
DATABASES = {
    "default": dj_database_url.config(
        default=os.environ.get("DATABASE_URL"),
        conn_max_age=0,
        ssl_require=True
    )
}
DATABASES["default"]["OPTIONS"] = {"sslmode": "require"}

# =====================================================
# AUTH
# =====================================================

AUTH_USER_MODEL = 'core.User'

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]


# =====================================================
# INTERNATIONALIZATION
# =====================================================

LANGUAGE_CODE = 'en-us'

# ✅ Indian Standard Time
TIME_ZONE = 'Asia/Kolkata'

USE_I18N = True
USE_TZ = True


# =====================================================
# STATIC FILES
# =====================================================

STATIC_URL = 'static/'

STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')

STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'
# =====================================================
# REST FRAMEWORK
# =====================================================

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    )
}


# =====================================================
# SIMPLE JWT SETTINGS
# =====================================================

SIMPLE_JWT = {
    # ✅ Admin stays logged in 6 hours
    'ACCESS_TOKEN_LIFETIME': timedelta(hours=8),

    # Refresh token valid for 1 day
    'REFRESH_TOKEN_LIFETIME': timedelta(days=1),

    'ROTATE_REFRESH_TOKENS': False,
    'BLACKLIST_AFTER_ROTATION': False,
}


# =====================================================
# CHANNELS (WebSocket Support)
# =====================================================
# Use Redis when REDIS_URL is set. Without it, fall back to the in-memory layer,
# which works because the server runs as a single process (daphne).
if os.environ.get("REDIS_URL"):
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {"hosts": [os.environ["REDIS_URL"]]},
        },
    }
else:
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
