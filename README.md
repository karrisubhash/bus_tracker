# Real-Time College Bus Tracking Platform

> A multi-college (multi-tenant) Django platform for live college-bus tracking. Drivers stream GPS
> from a React Native app, the backend broadcasts each position over **Django Channels
> WebSockets**, and students and admins watch buses move on a live map. Each college's data is
> fully isolated.

[![Live](https://img.shields.io/badge/Live-Render-46E3B7?logo=render&logoColor=black)](https://college-bus-tracking-system-ri73.onrender.com)
[![Demo](https://img.shields.io/badge/Demo-YouTube-FF0000?logo=youtube&logoColor=white)](https://youtu.be/i2Xq8YOuVXY)
[![Django](https://img.shields.io/badge/Django-5.2_LTS-092E20?logo=django&logoColor=white)](#)
[![Channels](https://img.shields.io/badge/Django_Channels-4.3-0C4B33)](#)
[![Redis](https://img.shields.io/badge/Redis-DC382D?logo=redis&logoColor=white)](#)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)](#)

**🔗 Live app:** https://college-bus-tracking-system-ri73.onrender.com<br/>
**🎬 Demo video:** https://youtu.be/i2Xq8YOuVXY<br/>
**📱 Driver app:** [karrisubhash/Bus-Driver-Application](https://github.com/karrisubhash/Bus-Driver-Application)

---

## Problem

Students at our college had no way of knowing where their bus was. They waited at stops with no
idea of arrival times, and the transport office couldn't see which buses were running, delayed or
broken down.

## Key features

- **Multi-college SaaS.** Every bus, route, trip and user belongs to an `Organization`. All API
  queries, WebSocket groups and admin screens are scoped to the signed-in user's college, and tests
  enforce this.
- **Three roles:**
  - **Students** see their bus, their stop and an along-route arrival estimate at `/student/`
    (installable PWA).
  - **College admins** get a live map, trip history and a dashboard at `/admin-panel/`.
  - **Drivers** use the Android app or the browser fallback at `/driver/`.
- **College management console:** a scoped Django admin for buses, routes, stops (with timings) and
  users. It includes a **CSV bulk import** of students and drivers, and can turn a driven trip's GPS
  track into the route's road path.
- **Real time, scoped:** each ping is published to `org.<id>` (that college's admins) and
  `route.<id>` (students on that route). Clients fall back to polling if WebSockets are blocked.
- **Efficient hot path:**
  - A ping costs one row lock, one bulk insert and one update.
  - The live position lives on the `Trip` row, so live views never scan GPS history.
  - Jitter, GPS glitches and inaccurate fixes are filtered on every ping, and offline batches with
    device timestamps are accepted.
- **Auth:**
  - Web pages use secure session cookies (no tokens in localStorage).
  - Apps use JWT with rotating refresh tokens and a blacklist on logout.
  - Failed logins are rate-limited per user and per IP.
  - Deactivating a college signs out all of its users immediately.
- **Operations:**
  - Health check and Sentry hook.
  - A maintenance job that auto-closes abandoned trips and prunes GPS history.
  - Plan limits per college (`max_buses`).
  - Demo seeding plus a bus simulator for sales demos.

## Architecture

```mermaid
flowchart LR
    DA[React Native<br/>Driver App] -- "JWT · POST /api/v1/trips/{id}/pings/ (batched)" --> API[Django + DRF<br/>gunicorn + uvicorn]
    API --> PG[(PostgreSQL<br/>Organization · Trip · Stop · LocationPing)]
    API -- group_send --> RL[(Redis<br/>channel layer)]
    RL --> WS[Channels consumer<br/>ws/live/]
    WS -- "org.&lt;id&gt;" --> AD[Admin live map / dashboard]
    WS -- "route.&lt;id&gt;" --> ST[Student page + ETA]
```

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Django 5.2 LTS, Django REST Framework, SimpleJWT (rotation + blacklist) |
| Real time | Django Channels 4, channels-redis, uvicorn workers under gunicorn (ASGI) |
| Data | PostgreSQL (psycopg 3 + connection pool), Redis (cache, sessions, channel layer) |
| Frontend | Server-rendered pages + vanilla JS, Leaflet (self-hosted), strict CSP, PWA |
| Admin UI | django-jazzmin |
| Static | WhiteNoise (compressed, fingerprinted) |
| Deployment | Render Blueprint (`render.yaml`) or Docker Compose |
| Mobile | React Native ([driver app](https://github.com/karrisubhash/Bus-Driver-Application)) |

## Project structure

```
bus_tracker/
├── bus_tracker/          # settings (env-driven), ASGI router, URLs
├── core/
│   ├── models.py         # Organization, User(role), Bus, Route, Stop, Trip, LocationPing
│   ├── services.py       # trip lifecycle + ping ingestion (shared by API, admin, commands)
│   ├── views.py          # REST API (/api/v1/, legacy /api/)
│   ├── pages.py          # web pages (student, admin panel, driver web mode, PWA)
│   ├── consumers.py      # LiveConsumer (WebSocket) · realtime.py (fan-out)
│   ├── admin.py          # org-scoped admin + CSV import
│   ├── management/commands/   # maintenance, create_organization, import_users, seed_demo, simulate_trip
│   └── tests/            # 96 tests: API, tenancy isolation, WebSockets, admin, importer
├── templates/ · static/  # pages, CSS, JS, vendored Leaflet, PWA icons
├── docs/GO_LIVE_CHECKLIST.md
├── render.yaml · Dockerfile · docker-compose.yml · .env.example
└── requirements.txt · requirements-dev.txt
```

## Getting started (local)

```bash
git clone https://github.com/karrisubhash/bus_tracker.git
cd bus_tracker
python -m venv venv && venv\Scripts\activate         # Windows (source venv/bin/activate on Linux/macOS)
pip install -r requirements-dev.txt
echo DJANGO_DEBUG=1 > .env                           # SQLite + in-memory channels, no Redis needed
python manage.py migrate
python manage.py createsuperuser                     # platform owner
python manage.py seed_demo                           # demo college with routes, stops, buses, users
uvicorn bus_tracker.asgi:application --reload --port 8000
python manage.py simulate_trip --org demo            # second terminal: a bus moves on the map
```

Open http://localhost:8000 and sign in as `demo-admin` / `demo-pass-123` (or `demo-student1`).

> Use `uvicorn`, not `manage.py runserver`. `runserver` doesn't serve WebSockets.

All configuration is in environment variables. `.env.example` documents every one of them.

## Testing

```bash
python manage.py test core      # 96 tests, ~86% coverage
ruff check .
```

CI (`.github/workflows/ci.yml`) runs lint, a migration check, the tests on PostgreSQL, and
`check --deploy`.

## Deploying (Render)

`render.yaml` is a Blueprint: web service + PostgreSQL + Redis + a 15-minute maintenance cron.
Render → **New → Blueprint** → pick this repo. Then set the prompted variables:

| Variable | What to set |
|---|---|
| `DJANGO_ALLOWED_HOSTS` | Your domain |
| `DJANGO_ADMIN_URL` | An unguessable path |
| `MAP_TILE_URL` | A commercial tile provider |
| `SENTRY_DSN` | Optional, for error alerts |

Migrations run before each release, and `/healthz` gates traffic. The free web plan sleeps when
idle, which breaks live tracking, so use starter or above in production.

### Upgrading the existing single-college deployment

Migrations `0006–0008` move all existing data into one Organization (set `DEFAULT_ORG_NAME` /
`DEFAULT_ORG_SLUG` first, or rename it later in the admin). They also:

- close duplicate "ongoing" trips, keeping the newest per driver and per bus;
- copy the last live position from `BusCurrentLocation` onto the trip, then drop that table;
- drop the leftover `route.stops` / `route.polyline` columns if they still exist (a NOT NULL
  `stops` would otherwise break creating routes);
- give existing `role=admin` users access to the scoped admin site.

They were tested on a copy of a real SQLite DB and on PostgreSQL built from this repo's migrations.
**Back up the production database first**, and make sure `DJANGO_SECRET_KEY` is set (the app now
refuses to start without it). The old `/api/...` endpoints are still served, so already-installed
driver apps keep working.

### Self-hosting (Docker Compose)

```bash
cp .env.example .env      # edit secrets / hosts / POSTGRES_PASSWORD
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```

Put an HTTPS reverse proxy (Caddy / nginx) in front of port 8000.

## Onboarding a new college

```bash
python manage.py create_organization --name "ABC Engineering College" \
    --campus-lat 17.91 --campus-lon 83.42 --max-buses 25 \
    --admin-username abc-transport --admin-email transport@abc.edu
```

The command prints a temporary password, and the college admin must change it on first sign-in.
They then work in the admin site (**Manage** in the top bar):

1. **Organization:** check the campus location.
2. **Routes:** add stops (name, lat/lon, pickup time). For an exact road line, drive the route
   once, then use the trip action **Use GPS track as route path**.
3. **Buses:** registration number and default route.
4. **Users → Import from CSV:** students (roll number = username, route, stop) and drivers. The
   import is all-or-nothing and reports every bad row.

## Operations

| Task | How |
|---|---|
| Health | `GET /healthz` → `{"status":"ok","database":"ok","cache":"ok"}` (503 if the DB is down) |
| Housekeeping | `python manage.py maintenance` every 15 min. It closes trips with no GPS for `STALE_TRIP_HOURS`, deletes GPS history older than `PING_RETENTION_DAYS`, and clears sessions and expired tokens |
| Suspend a college | Admin → Organizations → untick **Is active** |
| Plan limits | Organization → **Max buses** |
| Demo for a prospect | `seed_demo --slug prospect --force`, then `simulate_trip --org prospect` |
| Scaling | Raise `WEB_CONCURRENCY` or add instances (Redis carries WebSocket fan-out). Keep `workers × DB_POOL_MAX_SIZE` below Postgres `max_connections` |

## API (v1)

Endpoints live under `/api/v1/`, and `/api/` stays as an alias for old apps. Authenticate with
`Authorization: Bearer <access>` or the web session.

| Method | Path | Who | Notes |
|---|---|---|---|
| POST | `token/` · `token/refresh/` · `token/logout/` | anyone | login → `{access, refresh, user}`; refresh rotates; logout blacklists |
| GET | `me/` | member | profile, college, student route/stop |
| GET | `driver/trips/` · `driver/options/` | driver | ongoing/scheduled/recent trips; buses and routes |
| POST | `driver/trips/start/` | driver | `{bus_id, route_id?}` or `{trip_id}` |
| POST | `trips/<id>/pings/` | trip driver | `{lat, lon, speed?, heading?, accuracy?, recorded_at?}` or `{pings: [...]}` (≤300) |
| POST | `trips/<id>/report-issue/` · `resolve-issue/` · `end/` | trip driver | |
| POST | `trips/<id>/claim/` | driver | legacy (v1 app) |
| GET | `trips/<id>/latest_ping/` · `route-path/` | admin, trip driver, students on that route | |
| GET | `routes/<id>/` | college members (students: own route only) | path + stops |
| GET | `student/my-bus/` | student | current trip(s) on their route |
| GET | `admin/stats/` · `admin/live-locations/` · `admin/ongoing-trips/` | college admin | |
| GET | `admin/trips/?status=&date=&route=&bus=&driver=&has_issue=1&q=&page=` | college admin | paginated |
| GET | `admin/trips/<id>/` | college admin | includes the GPS `track` |

**WebSocket:** `wss://<host>/ws/live/` (session cookie, or `?token=<access>` for apps). Admins
receive their whole college and students only their route. On connect the server sends
`{"type":"snapshot","buses":[...]}`, then these events: `bus_location`, `trip_started`,
`trip_ended`, `issue_reported`, `issue_resolved`.

## Future improvements

- Push notifications ("your bus is 5 minutes away") via Firebase Cloud Messaging.
- Parent accounts, a map-based stop/route editor, and on-time / distance reports.
- Password reset by email or SMS, per-college branding, regional languages, SSO.

See [`docs/GO_LIVE_CHECKLIST.md`](docs/GO_LIVE_CHECKLIST.md) for the remaining non-code steps
(map tiles contract, Play Store, privacy and legal).
