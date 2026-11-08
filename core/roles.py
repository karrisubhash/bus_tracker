"""The 'College admin' permission group used by college staff in the admin site."""

COLLEGE_ADMIN_GROUP = "College admin"

_PERMISSIONS = {
    "bus": ("add", "change", "delete", "view"),
    "route": ("add", "change", "delete", "view"),
    "stop": ("add", "change", "delete", "view"),
    "trip": ("add", "change", "delete", "view"),
    "user": ("add", "change", "delete", "view"),
    "organization": ("change", "view"),
}


def ensure_college_admin_group(**kwargs):
    from django.contrib.auth.models import Group, Permission

    group, _ = Group.objects.get_or_create(name=COLLEGE_ADMIN_GROUP)
    codenames = [f"{action}_{model}" for model, actions in _PERMISSIONS.items() for action in actions]
    group.permissions.set(Permission.objects.filter(content_type__app_label="core", codename__in=codenames))
    return group


def sync_staff_access(user):
    """College admins get admin-site access via the group; others lose it.

    Call after saving a user whose role may have changed. Superusers are
    never touched.
    """
    from django.contrib.auth.models import Group

    if user.is_superuser:
        return
    group = Group.objects.filter(name=COLLEGE_ADMIN_GROUP).first() or ensure_college_admin_group()
    should_be_staff = user.role == "admin" and user.organization_id is not None
    if user.is_staff != should_be_staff:
        user.is_staff = should_be_staff
        user.save(update_fields=["is_staff"])
    if should_be_staff:
        user.groups.add(group)
    else:
        user.groups.remove(group)
