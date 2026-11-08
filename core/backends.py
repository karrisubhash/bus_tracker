from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.signals import user_login_failed
from django.core.exceptions import PermissionDenied
from django.dispatch import receiver

from . import ratelimit


class OrgAwareModelBackend(ModelBackend):
    """ModelBackend that

    * blocks sign-in for users of a deactivated organization,
    * enforces the failed-login lockout for every login path,
    * loads the user's organization in the same query.
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None:
            username = kwargs.get(get_user_model().USERNAME_FIELD)
        if ratelimit.is_locked_out(request, username):
            raise PermissionDenied(ratelimit.LOCKOUT_MESSAGE)
        user = super().authenticate(request, username=username, password=password, **kwargs)
        if user is not None:
            ratelimit.reset(request, username)
        return user

    def user_can_authenticate(self, user):
        if not super().user_can_authenticate(user):
            return False
        if user.is_superuser:
            return True
        org = user.organization
        return org is not None and org.is_active

    def get_user(self, user_id):
        UserModel = get_user_model()
        try:
            user = UserModel._default_manager.select_related("organization").get(pk=user_id)
        except UserModel.DoesNotExist:
            return None
        return user if self.user_can_authenticate(user) else None


@receiver(user_login_failed)
def _count_failed_login(sender, credentials, request=None, **kwargs):
    ratelimit.register_failure(request, credentials.get("username"))
