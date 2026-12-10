"""Static files storage used in production (hashed, compressed, tolerant of missing source maps)."""

from whitenoise.storage import CompressedManifestStaticFilesStorage


class ForgivingManifestStaticFilesStorage(CompressedManifestStaticFilesStorage):
    """WhiteNoise's hashed + compressed storage that ignores *missing source maps*.

    Third-party CSS (the Bootswatch themes bundled with django-jazzmin) ends with a
    ``/*# sourceMappingURL=bootstrap.min.css.map */`` comment, but the ``.map`` files
    are not shipped. Plain manifest storage treats that as fatal, so ``collectstatic``
    (and therefore the Render / Docker build) fails. Browsers only request ``.map``
    files when dev tools are open, so leaving the reference as it is is harmless.

    Any other missing reference (images, fonts, ...) is still an error.
    """

    def hashed_name(self, name, *args, **kwargs):
        try:
            return super().hashed_name(name, *args, **kwargs)
        except ValueError:
            # The reference regex also captures the space before the closing "*/".
            if str(name).strip().endswith(".map"):
                return name
            raise
