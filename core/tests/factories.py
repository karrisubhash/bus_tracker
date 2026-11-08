"""Tiny test-data helpers (no external factory library needed)."""

import itertools

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from core.models import Bus, Organization, Route, Stop, Trip, User
from core.roles import sync_staff_access

PASSWORD = "Str0ng-pass-123"
_seq = itertools.count(1)


def make_org(**kw):
    n = next(_seq)
    defaults = {"name": f"College {n}", "slug": f"college-{n}", "campus_lat": 17.9, "campus_lon": 83.4}
    defaults.update(kw)
    return Organization.objects.create(**defaults)


def make_user(org, role=User.Role.STUDENT, **kw):
    n = next(_seq)
    username = kw.pop("username", f"{role}{n}")
    user = User.objects.create_user(username=username, password=PASSWORD, organization=org, role=role, **kw)
    if role == User.Role.ADMIN:
        sync_staff_access(user)
        user.refresh_from_db()
    return user


def make_route(org, name=None, stops=2, path=None):
    route = Route.objects.create(organization=org, name=name or f"Route {next(_seq)}", path=path or [])
    for i in range(stops):
        Stop.objects.create(route=route, name=f"Stop {i + 1}", sequence=i + 1, lat=17.70 + i * 0.01, lon=83.30 + i * 0.01)
    return route


def make_bus(org, route=None, **kw):
    return Bus.objects.create(
        organization=org, registration_no=kw.pop("registration_no", f"AP31 {next(_seq):04d}"), default_route=route, **kw
    )


def make_trip(org, bus=None, route=None, driver=None, status=Trip.Status.SCHEDULED, **kw):
    route = route or make_route(org)
    bus = bus or make_bus(org, route)
    return Trip.objects.create(organization=org, bus=bus, route=route, driver=driver, status=status, **kw)


def jwt_client(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(user).access_token}")
    return client


class BaseTestCase(TestCase):
    """Clears the shared cache (login lockouts / throttles) between tests."""

    def setUp(self):
        super().setUp()
        cache.clear()
