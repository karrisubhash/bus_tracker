"""Server-rendered web pages (students, college admins, driver web mode).

Pages use Django session auth (httpOnly cookie) -- no tokens in localStorage.
Page data is handed to static JS via ``json_script``.
"""

from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth import views as auth_views
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.templatetags.static import static
from django.urls import reverse, reverse_lazy
from django.views.decorators.cache import cache_control, never_cache
from django.views.decorators.http import require_GET

from .forms import LoginForm
from .models import Route, User
from .serializers import org_payload, route_payload, stop_payload

ROLE_HOME = {
    User.Role.ADMIN: "admin_dashboard",
    User.Role.STUDENT: "student_live",
    User.Role.DRIVER: "driver_web",
}


def _home_url_for(user):
    if user.organization_id is None:
        return "/" + settings.ADMIN_URL  # platform super-admin
    return reverse(ROLE_HOME.get(user.role, "login"))


def role_required(*roles):
    """Login + active organization + role check for page views."""

    def decorator(view):
        @wraps(view)
        @never_cache
        def wrapper(request, *args, **kwargs):
            user = request.user
            if not user.is_authenticated:
                return redirect(f"{reverse('login')}?next={request.path}")
            if user.organization_id is None and user.is_superuser:
                return redirect("/" + settings.ADMIN_URL)  # platform owner: no college pages
            if user.organization_id is None or not user.organization.is_active:
                logout(request)
                messages.error(request, "Your college's account is not active. Contact support.")
                return redirect("login")
            if user.must_change_password:
                return redirect("password_change")
            if user.role not in roles:
                return redirect(_home_url_for(user))
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


def _map_config(org):
    return {
        "tileUrl": settings.MAP_TILE_URL,
        "tileAttribution": settings.MAP_TILE_ATTRIBUTION,
        "maxZoom": settings.MAP_MAX_ZOOM,
        "defaultCenter": settings.MAP_DEFAULT_CENTER,
        "staleSeconds": settings.BUS_STALE_SECONDS,
        "org": org_payload(org),
        "wsPath": "/ws/live/",
    }


# --------------------------------------------------------------------------
# Auth pages
# --------------------------------------------------------------------------


@never_cache
def home(request):
    if not request.user.is_authenticated:
        return redirect("login")
    return redirect(_home_url_for(request.user))


class LoginView(auth_views.LoginView):
    template_name = "registration/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def get_default_redirect_url(self):
        return _home_url_for(self.request.user)


class PasswordChangeView(auth_views.PasswordChangeView):
    template_name = "registration/password_change.html"
    success_url = reverse_lazy("home")

    def form_valid(self, form):
        response = super().form_valid(form)
        user = form.user
        if user.must_change_password:
            user.must_change_password = False
            user.save(update_fields=["must_change_password"])
        messages.success(self.request, "Password updated.")
        return response


# --------------------------------------------------------------------------
# Student
# --------------------------------------------------------------------------


@role_required(User.Role.STUDENT)
def student_live(request):
    user = request.user
    route = None
    if user.route_id:
        route = route_payload(Route.objects.prefetch_related("stops").get(pk=user.route_id))
    config = _map_config(user.organization) | {
        "route": route,
        "stop": stop_payload(user.stop) if user.stop_id else None,
        "myBusUrl": reverse("student_my_bus"),
    }
    return render(request, "student_live.html", {"config": config})


# --------------------------------------------------------------------------
# College admin
# --------------------------------------------------------------------------


@role_required(User.Role.ADMIN)
def admin_dashboard(request):
    config = {"statsUrl": reverse("admin_stats"), "liveUrl": reverse("admin_live_locations")}
    return render(request, "admin_dashboard.html", {"config": config})


@role_required(User.Role.ADMIN)
def admin_live(request):
    config = _map_config(request.user.organization) | {
        "routeUrlTemplate": "/api/v1/routes/{id}/",
        "liveUrl": reverse("admin_live_locations"),
    }
    return render(request, "admin_live.html", {"config": config})


@role_required(User.Role.ADMIN)
def admin_trips(request):
    routes = Route.objects.filter(organization_id=request.user.organization_id).values("id", "name")
    config = {
        "tripsUrl": reverse("admin_trips"),
        "routes": list(routes),
        "timezone": request.user.organization.timezone,
        "adminTripUrl": "/" + settings.ADMIN_URL + "core/trip/{id}/change/",
    }
    return render(request, "admin_trips.html", {"config": config})


# --------------------------------------------------------------------------
# Driver (browser fallback for drivers without the Android app)
# --------------------------------------------------------------------------


@role_required(User.Role.DRIVER)
def driver_web(request):
    config = {
        "api": "/api/v1/",
        "pingIntervalMs": 5000,
        "driver": request.user.display_name,
    }
    return render(request, "driver_web.html", {"config": config})


# --------------------------------------------------------------------------
# PWA plumbing
# --------------------------------------------------------------------------


@require_GET
@cache_control(max_age=3600)
def manifest(request):
    return JsonResponse(
        {
            "name": settings.PRODUCT_NAME,
            "short_name": "Bus Tracker",
            "start_url": "/",
            "scope": "/",
            "display": "standalone",
            "background_color": "#ffffff",
            "theme_color": "#1d4ed8",
            "orientation": "portrait",
            "icons": [
                {"src": static("icons/icon-192.png"), "sizes": "192x192", "type": "image/png"},
                {"src": static("icons/icon-512.png"), "sizes": "512x512", "type": "image/png"},
                {"src": static("icons/icon-maskable-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
            ],
        },
        content_type="application/manifest+json",
    )


@require_GET
@cache_control(no_cache=True)
def service_worker(request):
    body = render_to_string(
        "sw.js",
        {
            "offline_url": reverse("offline"),
            "precache": [
                reverse("offline"),
                static("css/app.css"),
                static("js/common.js"),
                static("icons/icon-192.png"),
            ],
        },
    )
    return HttpResponse(body, content_type="application/javascript")


@require_GET
def offline(request):
    return render(request, "offline.html")
