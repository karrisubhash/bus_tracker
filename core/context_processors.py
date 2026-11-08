from django.conf import settings


def app_context(request):
    user = getattr(request, "user", None)
    org = None
    if user is not None and user.is_authenticated and getattr(user, "organization_id", None):
        org = user.organization
    return {
        "product_name": settings.PRODUCT_NAME,
        "support_email": settings.SUPPORT_EMAIL,
        "current_org": org,
        "admin_url": "/" + settings.ADMIN_URL,
    }
