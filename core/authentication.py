from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import AuthenticationFailed
from rest_framework_simplejwt.settings import api_settings

from .models import User


class OrgJWTAuthentication(JWTAuthentication):
    """JWT auth that loads the organization in one query and rejects users
    whose account or organization has been deactivated (token still valid)."""

    def get_user(self, validated_token):
        try:
            user_id = validated_token[api_settings.USER_ID_CLAIM]
        except KeyError:
            raise AuthenticationFailed("Token contained no recognizable user identification") from None
        try:
            user = User.objects.select_related("organization").get(**{api_settings.USER_ID_FIELD: user_id})
        except User.DoesNotExist:
            raise AuthenticationFailed("User not found", code="user_not_found") from None
        if not user.is_active:
            raise AuthenticationFailed("User is inactive", code="user_inactive")
        if not user.is_superuser and (user.organization is None or not user.organization.is_active):
            raise AuthenticationFailed("Organization is inactive", code="organization_inactive")
        return user
