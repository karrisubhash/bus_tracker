import tempfile

from django.core.management import call_command
from django.test import SimpleTestCase, override_settings


class ProductionStaticBuildTests(SimpleTestCase):
    """Dev/test runs use plain static storage, so a broken production build went unnoticed."""

    def test_collectstatic_works_with_production_storage(self):
        with tempfile.TemporaryDirectory() as root, override_settings(
            STATIC_ROOT=root,
            STORAGES={
                "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
                "staticfiles": {"BACKEND": "bus_tracker.staticstorage.ForgivingManifestStaticFilesStorage"},
            },
        ):
            call_command("collectstatic", interactive=False, verbosity=0)
