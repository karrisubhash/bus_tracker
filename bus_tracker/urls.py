from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path
from django.views.generic import RedirectView

from core import pages

admin.site.site_header = settings.PRODUCT_NAME
admin.site.site_title = f"{settings.PRODUCT_NAME} admin"

urlpatterns = [
    path("", pages.home, name="home"),
    # Auth
    path("login/", pages.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("password/", pages.PasswordChangeView.as_view(), name="password_change"),
    # Students
    path("student/", pages.student_live, name="student_live"),
    # College admins
    path("admin-panel/", pages.admin_dashboard, name="admin_dashboard"),
    path("admin-panel/live/", pages.admin_live, name="admin_live"),
    path("admin-panel/trips/", pages.admin_trips, name="admin_trips_page"),
    # Drivers without the app
    path("driver/", pages.driver_web, name="driver_web"),
    # Django admin (data management)
    path(settings.ADMIN_URL, admin.site.urls),
    # API
    path("api/v1/", include("core.urls")),
    path("api/", include(("core.urls", "core"), namespace="legacy_api")),
    # PWA
    path("manifest.webmanifest", pages.manifest, name="manifest"),
    path("sw.js", pages.service_worker, name="service_worker"),
    path("offline/", pages.offline, name="offline"),
    # Old URLs -> new pages (keeps bookmarks working)
    path("student-login/", RedirectView.as_view(pattern_name="login", permanent=True)),
    path("student-live/", RedirectView.as_view(pattern_name="student_live", permanent=True)),
    path("admin-panel/login/", RedirectView.as_view(pattern_name="login", permanent=True)),
    path("admin-panel/dashboard/", RedirectView.as_view(pattern_name="admin_dashboard", permanent=True)),
    path("admin-panel/table/", RedirectView.as_view(pattern_name="admin_trips_page", permanent=True)),
]
