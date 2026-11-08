"""API routes. Mounted at /api/v1/ (current) and /api/ (legacy driver app)."""

from django.urls import path
from rest_framework_simplejwt.views import TokenBlacklistView, TokenRefreshView

from . import views

urlpatterns = [
    # Auth
    path("token/", views.LoginView.as_view(), name="token_obtain"),
    path("token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("token/logout/", TokenBlacklistView.as_view(), name="token_logout"),
    path("me/", views.me, name="me"),
    # Driver
    path("driver/trips/", views.driver_trips, name="driver_trips"),
    path("driver/options/", views.driver_options, name="driver_options"),
    path("driver/trips/start/", views.driver_start_trip, name="driver_start_trip"),
    # Trips
    path("trips/", views.trip_list, name="trip_list"),
    path("trips/<int:trip_id>/claim/", views.claim_trip, name="trip_claim"),
    path("trips/<int:trip_id>/pings/", views.LocationPingCreateView.as_view(), name="trip_pings"),
    path("trips/<int:trip_id>/latest_ping/", views.latest_ping, name="trip_latest_ping"),
    path("trips/<int:trip_id>/route-path/", views.trip_route_path, name="trip_route_path"),
    path("trips/<int:trip_id>/end/", views.end_trip, name="trip_end"),
    path("trips/<int:trip_id>/report-issue/", views.report_issue, name="trip_report_issue"),
    path("trips/<int:trip_id>/issue/", views.report_issue),  # legacy alias
    path("trips/<int:trip_id>/resolve-issue/", views.resolve_issue, name="trip_resolve_issue"),
    path("routes/<int:route_id>/", views.route_detail, name="route_detail"),
    # Student
    path("student/my-bus/", views.my_bus, name="student_my_bus"),
    # College admin
    path("admin/stats/", views.admin_stats, name="admin_stats"),
    path("admin/trips/", views.admin_trips, name="admin_trips"),
    path("admin/trips/<int:trip_id>/", views.admin_trip_detail, name="admin_trip_detail"),
    path("admin/live-locations/", views.admin_live_locations, name="admin_live_locations"),
    path("admin/ongoing-trips/", views.admin_ongoing_trips, name="admin_ongoing_trips"),
    path("admin/completed-trips/", views.admin_trips, {"forced_status": "completed"}, name="admin_completed_trips"),
    path("admin/delete-all-pings/", views.delete_all_pings, name="admin_delete_pings"),
]
