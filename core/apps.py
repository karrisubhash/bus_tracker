from django.apps import AppConfig
from django.db.models.signals import post_migrate


class CoreConfig(AppConfig):
    name = "core"
    verbose_name = "Bus tracking"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from . import backends, checks  # noqa: F401  (register signal receivers / system checks)
        from .roles import ensure_college_admin_group

        post_migrate.connect(ensure_college_admin_group, sender=self, dispatch_uid="core.college_admin_group")
