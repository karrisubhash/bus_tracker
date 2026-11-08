"""WebSocket authentication: Django session cookie, or a JWT in ``?token=``."""

from urllib.parse import parse_qs

from channels.auth import AuthMiddlewareStack
from channels.db import database_sync_to_async
from channels.middleware import BaseMiddleware
from django.contrib.auth.models import AnonymousUser


@database_sync_to_async
def _user_from_jwt(raw_token):
    from rest_framework_simplejwt.exceptions import TokenError
    from rest_framework_simplejwt.settings import api_settings
    from rest_framework_simplejwt.tokens import AccessToken

    from .models import User

    try:
        token = AccessToken(raw_token)
    except TokenError:
        return AnonymousUser()
    user = (
        User.objects.select_related("organization")
        .filter(**{api_settings.USER_ID_FIELD: token.get(api_settings.USER_ID_CLAIM), "is_active": True})
        .first()
    )
    return user or AnonymousUser()


class JWTQueryAuthMiddleware(BaseMiddleware):
    async def __call__(self, scope, receive, send):
        query = parse_qs(scope.get("query_string", b"").decode())
        token = (query.get("token") or [None])[0]
        if token:
            scope = dict(scope, user=await _user_from_jwt(token))
        return await super().__call__(scope, receive, send)


def LiveAuthMiddlewareStack(inner):
    return AuthMiddlewareStack(JWTQueryAuthMiddleware(inner))
