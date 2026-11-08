"""Bulk import of students / drivers from CSV (admin page + management command).

CSV columns (header row required, case-insensitive, Excel-friendly):

    username*, first_name, last_name, name, email, phone, role, route, stop, password

* ``username`` is usually the roll number (aliases: roll_no, roll_number).
* ``role`` is ``student`` (default) or ``driver``.
* ``route`` / ``stop`` are matched by name within the college.
* Rows without ``password`` use the default password given to the importer.

The import is all-or-nothing: if any row has an error nothing is saved.
"""

import csv
import io
from dataclasses import dataclass, field

from django.contrib.auth.hashers import make_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models.functions import Lower

from .models import Route, User

MAX_ROWS = 20_000
MIN_PASSWORD_LENGTH = 8
IMPORTABLE_ROLES = {User.Role.STUDENT, User.Role.DRIVER}

HEADER_ALIASES = {
    "roll_no": "username",
    "roll_number": "username",
    "rollno": "username",
    "user": "username",
    "login": "username",
    "full_name": "name",
    "student_name": "name",
    "mobile": "phone",
    "phone_number": "phone",
    "route_name": "route",
    "bus_route": "route",
    "stop_name": "stop",
    "boarding_point": "stop",
    "pickup_point": "stop",
    "e-mail": "email",
    "email_address": "email",
}

TEMPLATE_CSV = (
    "username,first_name,last_name,email,phone,role,route,stop,password\n"
    "21A91A0501,Ananya,Rao,ananya@example.edu,9876543210,student,Route 1,Main Gate,\n"
    "driver.ramesh,Ramesh,K,,9876500000,driver,,,\n"
)


@dataclass
class ImportResult:
    created: int = 0
    updated: int = 0
    errors: list = field(default_factory=list)  # [(line_no, message)]
    dry_run: bool = False

    @property
    def ok(self):
        return not self.errors


def _decode(raw):
    if isinstance(raw, str):
        return raw
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("Could not read the file. Save it as CSV (UTF-8).")


def _normalise_header(name):
    key = (name or "").strip().lower().replace(" ", "_")
    return HEADER_ALIASES.get(key, key)


def import_users(organization, raw, *, default_password=None, update_existing=False, dry_run=False):
    """Validate and import users. ``raw`` is bytes or str of a CSV file."""
    result = ImportResult(dry_run=dry_run)
    try:
        text = _decode(raw)
    except ValueError as exc:
        result.errors.append((0, str(exc)))
        return result

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        result.errors.append((0, "The file is empty."))
        return result
    reader.fieldnames = [_normalise_header(h) for h in reader.fieldnames]
    if "username" not in reader.fieldnames:
        result.errors.append((1, "Missing required 'username' column."))
        return result

    if default_password and len(default_password) < MIN_PASSWORD_LENGTH:
        result.errors.append((0, f"Default password must be at least {MIN_PASSWORD_LENGTH} characters."))
        return result

    routes = {r.name.strip().lower(): r for r in Route.objects.filter(organization=organization).prefetch_related("stops")}
    stops = {
        (r_key, s.name.strip().lower()): s for r_key, r in routes.items() for s in r.stops.all()
    }

    rows = []
    seen = set()
    username_validator = UnicodeUsernameValidator()
    for line_no, row in enumerate(reader, start=2):
        if line_no - 1 > MAX_ROWS:
            result.errors.append((line_no, f"Too many rows (max {MAX_ROWS}). Split the file."))
            break
        row = {k: (v or "").strip() for k, v in row.items() if k}
        if not any(row.values()):
            continue  # blank line
        username = row.get("username", "")
        errors = []
        if not username:
            errors.append("username is required")
        else:
            try:
                username_validator(username)
            except ValidationError:
                errors.append("username may only contain letters, digits and @ . + - _")
            if len(username) > 150:
                errors.append("username is longer than 150 characters")
            if username.lower() in seen:
                errors.append("duplicate username in file")
            seen.add(username.lower())

        role = (row.get("role") or "student").lower()
        if role not in IMPORTABLE_ROLES:
            errors.append("role must be 'student' or 'driver'")

        first, last = row.get("first_name", ""), row.get("last_name", "")
        if not first and not last and row.get("name"):
            parts = row["name"].split(None, 1)
            first, last = parts[0], parts[1] if len(parts) > 1 else ""

        email = row.get("email", "")
        if email:
            try:
                validate_email(email)
            except ValidationError:
                errors.append(f"invalid email '{email}'")

        route = stop = None
        route_name = row.get("route", "")
        if route_name:
            route = routes.get(route_name.lower())
            if route is None:
                errors.append(f"unknown route '{route_name}'")
        stop_name = row.get("stop", "")
        if stop_name:
            if route is None:
                if route_name == "":
                    errors.append("stop given without a route")
            else:
                stop = stops.get((route_name.lower(), stop_name.lower()))
                if stop is None:
                    errors.append(f"stop '{stop_name}' is not on route '{route.name}'")

        password = row.get("password", "")
        if password and len(password) < MIN_PASSWORD_LENGTH:
            errors.append(f"password must be at least {MIN_PASSWORD_LENGTH} characters")

        if errors:
            result.errors.append((line_no, "; ".join(errors)))
            continue
        rows.append(
            {
                "line": line_no,
                "username": username,
                "first_name": first[:150],
                "last_name": last[:150],
                "email": email,
                "phone": row.get("phone", "")[:20],
                "role": role,
                "route": route,
                "stop": stop,
                "password": password,
            }
        )

    if not rows and not result.errors:
        result.errors.append((0, "No data rows found."))
    if not rows:
        return result

    # Usernames are unique platform-wide; compare case-insensitively so
    # "21a91a0501" and "21A91A0501" can't both exist.
    lowered = [r["username"].lower() for r in rows]
    existing = {
        u.username.lower(): u
        for u in User.objects.annotate(username_lower=Lower("username")).filter(username_lower__in=lowered)
    }
    to_create, to_update = [], []
    default_hash = make_password(default_password) if default_password else None

    for r in rows:
        user = existing.get(r["username"].lower())
        if user is not None:
            if user.organization_id != organization.id or user.is_superuser:
                result.errors.append((r["line"], f"username '{r['username']}' is already taken"))
                continue
            if not update_existing:
                result.errors.append((r["line"], f"'{r['username']}' already exists (tick 'update existing')"))
                continue
            if user.role not in IMPORTABLE_ROLES:
                result.errors.append((r["line"], f"'{r['username']}' is an admin account; edit it manually"))
                continue
            for attr in ("first_name", "last_name", "email", "phone", "role"):
                if r[attr]:
                    setattr(user, attr, r[attr])
            if r["route"] is not None:  # blank route cell = leave assignment unchanged
                user.route, user.stop = r["route"], r["stop"]
            if r["password"]:
                user.password = make_password(r["password"])
                user.must_change_password = True
            to_update.append(user)
        else:
            if not r["password"] and not default_hash:
                result.errors.append((r["line"], "no password in the file and no default password given"))
                continue
            to_create.append(
                User(
                    organization=organization,
                    username=r["username"],
                    first_name=r["first_name"],
                    last_name=r["last_name"],
                    email=r["email"],
                    phone=r["phone"],
                    role=r["role"],
                    route=r["route"],
                    stop=r["stop"],
                    password=make_password(r["password"]) if r["password"] else default_hash,
                    must_change_password=True,
                )
            )

    if result.errors:
        return result

    result.created, result.updated = len(to_create), len(to_update)
    if dry_run:
        return result
    with transaction.atomic():
        User.objects.bulk_create(to_create, batch_size=500)
        if to_update:
            User.objects.bulk_update(
                to_update,
                ["first_name", "last_name", "email", "phone", "role", "route", "stop", "password", "must_change_password"],
                batch_size=500,
            )
    return result
