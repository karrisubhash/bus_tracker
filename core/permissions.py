from rest_framework.permissions import BasePermission

from .models import User


def is_active_member(user):
    return bool(
        user
        and user.is_authenticated
        and user.organization_id
        and user.organization.is_active
    )


class ActiveOrgMember(BasePermission):
    message = "Your account is not linked to an active organization."

    def has_permission(self, request, view):
        return is_active_member(request.user)


class _RolePermission(ActiveOrgMember):
    roles = ()

    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.role in self.roles


class IsCollegeAdmin(_RolePermission):
    message = "College admins only."
    roles = (User.Role.ADMIN,)


class IsDriver(_RolePermission):
    message = "Drivers only."
    roles = (User.Role.DRIVER,)


class IsStudent(_RolePermission):
    message = "Students only."
    roles = (User.Role.STUDENT,)


def can_view_trip(user, trip):
    """Who may see a trip's live position / route."""
    if not is_active_member(user) or trip.organization_id != user.organization_id:
        return False
    if user.role == User.Role.ADMIN:
        return True
    if user.role == User.Role.DRIVER:
        return trip.driver_id == user.id
    if user.role == User.Role.STUDENT:
        return user.route_id is not None and trip.route_id == user.route_id
    return False


def can_view_route(user, route):
    if not is_active_member(user) or route.organization_id != user.organization_id:
        return False
    if user.role == User.Role.STUDENT:
        return user.route_id == route.id
    return True
