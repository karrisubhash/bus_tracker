"""Admin site = management console.

* Platform super-admins (is_superuser) see and manage every college.
* College admins (role=admin, is_staff, 'College admin' group) see only
  their own college's data and can never touch superusers or other colleges.
"""

from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.template.response import TemplateResponse
from django.urls import path, reverse

from . import services
from .forms import UserImportForm
from .importers import TEMPLATE_CSV, import_users
from .models import Bus, LocationPing, Organization, Route, Stop, Trip, User
from .roles import sync_staff_access

admin.site.index_title = "Manage your college"


def _org_id(request):
    return request.user.organization_id


class OrgScopedAdmin(admin.ModelAdmin):
    """Restricts a model admin to the signed-in college admin's organization."""

    org_lookup = "organization"  # ORM path from this model to Organization

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.user.is_superuser:
            return qs
        if not _org_id(request):
            return qs.none()
        return qs.filter(**{f"{self.org_lookup}_id": _org_id(request)})

    def _owns_org_field(self):
        return self.org_lookup == "organization"

    def get_exclude(self, request, obj=None):
        exclude = list(super().get_exclude(request, obj) or [])
        if not request.user.is_superuser and self._owns_org_field():
            exclude.append("organization")
        return exclude

    def get_list_filter(self, request):
        filters = list(super().get_list_filter(request))
        if request.user.is_superuser and self._owns_org_field():
            filters.insert(0, "organization")
        return filters

    def get_list_display(self, request):
        display = list(super().get_list_display(request))
        if request.user.is_superuser and self._owns_org_field() and "organization" not in display:
            display.append("organization")
        return display

    def get_form(self, request, obj=None, change=False, **kwargs):
        form = super().get_form(request, obj, change=change, **kwargs)
        if request.user.is_superuser or not self._owns_org_field():
            return form
        org_id = _org_id(request)

        class ScopedForm(form):
            def __init__(self, *args, **kw):
                super().__init__(*args, **kw)
                if getattr(self.instance, "organization_id", None) is None:
                    self.instance.organization_id = org_id

        return ScopedForm

    def save_model(self, request, obj, form, change):
        if not request.user.is_superuser and self._owns_org_field():
            obj.organization_id = _org_id(request)
        super().save_model(request, obj, form, change)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if not request.user.is_superuser:
            org_id = _org_id(request)
            model = db_field.related_model
            if model in (Route, Bus):
                kwargs["queryset"] = model.objects.filter(organization_id=org_id)
            elif model is Stop:
                kwargs["queryset"] = Stop.objects.filter(route__organization_id=org_id).select_related("route")
            elif model is User:
                kwargs["queryset"] = User.objects.filter(organization_id=org_id, role=User.Role.DRIVER)
            elif model is Organization:
                kwargs["queryset"] = Organization.objects.filter(pk=org_id)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


# ==========================================================================
# Organization
# ==========================================================================


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "is_active", "bus_count", "student_count", "max_buses", "created_at")
    list_filter = ("is_active",)
    search_fields = ("name", "slug", "contact_email")
    prepopulated_fields = {"slug": ("name",)}
    fieldsets = (
        (None, {"fields": ("name", "slug", "is_active", "max_buses")}),
        ("Campus & map", {"fields": ("campus_name", "campus_lat", "campus_lon", "map_zoom", "timezone")}),
        ("Contact", {"fields": ("contact_name", "contact_email", "contact_phone")}),
    )

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs if request.user.is_superuser else qs.filter(pk=_org_id(request))

    def get_readonly_fields(self, request, obj=None):
        if request.user.is_superuser:
            return ()
        return ("name", "slug", "is_active", "max_buses")

    def get_prepopulated_fields(self, request, obj=None):
        return self.prepopulated_fields if request.user.is_superuser else {}

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    @admin.display(description="Active buses")
    def bus_count(self, obj):
        return obj.buses.filter(is_active=True).count()

    @admin.display(description="Students")
    def student_count(self, obj):
        return obj.users.filter(role=User.Role.STUDENT, is_active=True).count()


# ==========================================================================
# Fleet
# ==========================================================================


@admin.register(Bus)
class BusAdmin(OrgScopedAdmin):
    list_display = ("registration_no", "name", "capacity", "default_route", "is_active")
    list_filter = ("is_active",)
    search_fields = ("registration_no", "name")
    list_select_related = ("default_route",)


class StopInline(admin.TabularInline):
    model = Stop
    extra = 1
    fields = ("sequence", "name", "lat", "lon", "scheduled_time")
    ordering = ("sequence",)


@admin.register(Route)
class RouteAdmin(OrgScopedAdmin):
    list_display = ("name", "stop_count", "student_count", "has_path", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name",)
    inlines = [StopInline]

    @admin.display(description="Stops")
    def stop_count(self, obj):
        return obj.stops.count()

    @admin.display(description="Students")
    def student_count(self, obj):
        return obj.students.filter(is_active=True).count()

    @admin.display(boolean=True, description="Road path")
    def has_path(self, obj):
        return bool(obj.path) and len(obj.path) >= 2


# ==========================================================================
# Trips
# ==========================================================================


@admin.register(Trip)
class TripAdmin(OrgScopedAdmin):
    list_display = ("id", "bus", "route", "driver", "status", "start_time", "end_time", "issue_flag", "last_ping_at")
    # RelatedOnlyFieldListFilter: the default filter would list every college's routes.
    list_filter = ("status", "has_issue", ("route", admin.RelatedOnlyFieldListFilter))
    search_fields = ("bus__registration_no", "route__name", "driver__username", "driver__first_name")
    list_select_related = ("bus", "route", "driver", "organization")
    date_hierarchy = "created_at"
    readonly_fields = (
        "created_at",
        "issue_reported_at",
        "last_lat",
        "last_lon",
        "last_speed",
        "last_heading",
        "last_location_at",
        "last_ping_at",
    )
    fieldsets = (
        (None, {"fields": ("organization", "bus", "route", "driver", "status")}),
        ("Timing", {"fields": ("created_at", "start_time", "end_time")}),
        ("Issue", {"fields": ("has_issue", "issue_text", "issue_reported_at")}),
        (
            "Last known position",
            {
                "classes": ("collapse",),
                "fields": ("last_lat", "last_lon", "last_speed", "last_heading", "last_location_at", "last_ping_at"),
            },
        ),
    )
    actions = ["end_selected_trips", "use_track_as_route_path"]

    def get_fieldsets(self, request, obj=None):
        fieldsets = super().get_fieldsets(request, obj)
        if request.user.is_superuser:
            return fieldsets
        first = (None, {"fields": tuple(f for f in fieldsets[0][1]["fields"] if f != "organization")})
        return (first, *fieldsets[1:])

    @admin.display(boolean=True, description="Issue")
    def issue_flag(self, obj):
        return obj.has_issue

    @admin.action(description="End selected ongoing trips")
    def end_selected_trips(self, request, queryset):
        count = 0
        for trip_id in queryset.filter(status=Trip.Status.ONGOING).values_list("id", flat=True):
            services.end_trip(trip_id)
            count += 1
        self.message_user(request, f"Ended {count} trip(s).", messages.SUCCESS)

    @admin.action(description="Use GPS track as route path")
    def use_track_as_route_path(self, request, queryset):
        if queryset.count() != 1:
            self.message_user(request, "Select exactly one trip.", messages.ERROR)
            return
        trip = queryset.select_related("route").first()
        points = services.route_path_from_trip(trip)
        if len(points) < 2:
            self.message_user(request, "This trip has no recorded GPS track.", messages.ERROR)
            return
        trip.route.path = points
        trip.route.save(update_fields=["path"])
        self.message_user(
            request, f"Route '{trip.route.name}' path updated with {len(points)} points.", messages.SUCCESS
        )


@admin.register(LocationPing)
class LocationPingAdmin(admin.ModelAdmin):
    """Read-only, platform admins only (can be millions of rows)."""

    list_display = ("id", "trip", "lat", "lon", "speed", "accuracy", "recorded_at", "timestamp")
    raw_id_fields = ("trip",)
    show_full_result_count = False
    list_per_page = 100

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


# ==========================================================================
# Users (+ CSV import)
# ==========================================================================


class CollegeUserCreationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username",)


class CollegeUserChangeForm(UserChangeForm):
    class Meta(UserChangeForm.Meta):
        model = User


@admin.register(User)
class UserAdmin(OrgScopedAdmin, BaseUserAdmin):
    form = CollegeUserChangeForm
    add_form = CollegeUserCreationForm
    list_display = ("username", "full_name", "role", "route", "stop", "phone", "is_active")
    list_filter = ("role", "is_active", ("route", admin.RelatedOnlyFieldListFilter))
    search_fields = ("username", "first_name", "last_name", "email", "phone")
    list_select_related = ("route", "stop", "organization")
    ordering = ("username",)
    change_list_template = "admin/core/user/change_list.html"

    _college_fieldsets = (
        (None, {"fields": ("username", "password")}),
        ("Personal info", {"fields": ("first_name", "last_name", "email", "phone")}),
        ("Bus assignment", {"fields": ("role", "route", "stop")}),
        ("Status", {"fields": ("is_active", "must_change_password", "last_login", "date_joined")}),
    )
    _college_add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("username", "password1", "password2", "role", "first_name", "last_name", "phone", "route", "stop"),
            },
        ),
    )

    def get_fieldsets(self, request, obj=None):
        if request.user.is_superuser:
            if obj is None:
                return (
                    (None, {"classes": ("wide",), "fields": ("username", "password1", "password2")}),
                    ("Organization & role", {"fields": ("organization", "role", "route", "stop")}),
                )
            return (
                *BaseUserAdmin.fieldsets,
                ("Organization & bus", {"fields": ("organization", "role", "phone", "route", "stop", "must_change_password")}),
            )
        return self._college_add_fieldsets if obj is None else self._college_fieldsets

    def get_readonly_fields(self, request, obj=None):
        return () if request.user.is_superuser else ("last_login", "date_joined")

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if not request.user.is_superuser:
            qs = qs.filter(is_superuser=False)  # college admins can never edit platform admins
        return qs

    def save_model(self, request, obj, form, change):
        if not request.user.is_superuser:
            obj.is_superuser = False
        super().save_model(request, obj, form, change)
        sync_staff_access(obj)

    @admin.display(description="Name", ordering="first_name")
    def full_name(self, obj):
        return obj.get_full_name()

    # ---- CSV import -----------------------------------------------------

    def get_urls(self):
        custom = [
            path("import/", self.admin_site.admin_view(self.import_view), name="core_user_import"),
            path("import/template.csv", self.admin_site.admin_view(self.import_template), name="core_user_import_template"),
        ]
        return custom + super().get_urls()

    def import_template(self, request):
        response = HttpResponse(TEMPLATE_CSV, content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="users-template.csv"'
        return response

    def import_view(self, request):
        if not self.has_add_permission(request):
            raise PermissionDenied
        result = None
        form = UserImportForm(user=request.user)
        if request.method == "POST":
            form = UserImportForm(request.POST, request.FILES, user=request.user)
            if form.is_valid():
                org = form.target_organization()
                if org is None:
                    raise PermissionDenied
                result = import_users(
                    org,
                    form.cleaned_data["file"].read(),
                    default_password=form.cleaned_data["default_password"] or None,
                    update_existing=form.cleaned_data["update_existing"],
                    dry_run=form.cleaned_data["dry_run"],
                )
                if result.ok and not result.dry_run:
                    self.message_user(
                        request, f"Imported: {result.created} created, {result.updated} updated.", messages.SUCCESS
                    )
                    form = UserImportForm(user=request.user)
        context = {
            **self.admin_site.each_context(request),
            "form": form,
            "result": result,
            "opts": self.model._meta,
            "title": "Import students & drivers from CSV",
            "template_url": reverse("admin:core_user_import_template"),
        }
        return TemplateResponse(request, "admin/core/user/import.html", context)
