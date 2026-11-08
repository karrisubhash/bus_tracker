# Go-live checklist (before selling to colleges)

The code is production-ready. What follows still has to be done by you: accounts, contracts,
store listings and legal.

## 1. First production deploy (upgrading the current Render service)

- [ ] **Back up the production Postgres** (Render → database → Backups / `pg_dump`).
- [ ] Commit this work on a branch, then open a PR. CI runs the tests on Postgres.
- [ ] Deploy with `render.yaml` (Blueprint). It adds Redis and the maintenance cron. You can also
      add Redis to the existing service by hand and set the env vars from `.env.example`.
- [ ] Set `DEFAULT_ORG_NAME` / `DEFAULT_ORG_SLUG` *before* the first deploy. The migration puts
      the current college's data under that organization.
- [ ] Make sure `DJANGO_SECRET_KEY` is set on the service. The old code silently used a random key
      (logging everyone out on every restart); the new code refuses to start without one. A key
      was once committed to git history, so don't reuse it: generate a new one.
- [ ] Set `DJANGO_ADMIN_URL`, `MAP_TILE_URL`, `SENTRY_DSN` and `SUPPORT_EMAIL`.
- [ ] After the deploy, check that `/healthz` returns ok and `manage.py check --deploy` is clean.
- [ ] Sign in as an existing admin and confirm the live map and trips page work.
- [ ] Confirm drivers on the **old app** can still log in and send location (legacy API is kept).
- [ ] Ship driver app v2 to all drivers, then lower `JWT_ACCESS_MINUTES` to 30.

## 2. Accounts and services you need to pay for

| Item | Why | Notes |
|---|---|---|
| Map tiles (MapTiler / Stadia / Thunderforest) | OpenStreetMap's free tiles forbid commercial use | Usually a few $ per month at this scale |
| Render paid plans (web starter+, Postgres, Key Value) | The free web plan sleeps, which breaks live tracking | Or a VPS with `docker-compose.yml` |
| Domain + email | Professional URL (`track.yourbrand.in`) and a support address | Add the domain to `DJANGO_ALLOWED_HOSTS` |
| Sentry (free tier works) | Get alerted on errors before colleges call you | Set `SENTRY_DSN` |
| Google Play developer account | Publishing the driver app | One-time fee |

## 3. Driver app on the Play Store

- [ ] **Upgrade React Native.** Google Play requires new apps and updates to target a recent
      Android API level (35+ at the time of writing). This project is on RN 0.73 / targetSdk 33,
      so upgrade with the React Native Upgrade Helper before the first Play Store release.
- [ ] Create the upload keystore and the `MYAPP_UPLOAD_*` gradle properties
      (`BusDriverApp/README.md`). **Back up the keystore.** Losing it means you can never update
      the app.
- [ ] Change `applicationId` from `com.busdriverapp` to your own id (e.g. `in.yourbrand.driver`)
      before the first upload. It can't change afterwards.
- [ ] Play Console declarations: Data safety (precise location, collected while a trip is
      running), foreground-service "location" justification (short screen recording), and a
      privacy policy URL.
- [ ] iOS drivers can use the browser mode at `/driver/` for now. A native iOS build needs
      background-location setup and Apple review.

## 4. Legal and privacy (get a lawyer to review)

You process students' and drivers' **location data** for colleges. In India this falls under the
**Digital Personal Data Protection Act, 2023** and its rules.

- [ ] **Privacy policy** and **terms of service** on your site, linked from the login page and the
      store listing.
- [ ] **Data processing agreement** with each college. The college decides why data is collected;
      you process it on its behalf. Cover retention, security, breach notification and deletion
      when the contract ends.
- [ ] **Retention.** GPS history is deleted after `PING_RETENTION_DAYS` (default 30). Pick a number
      you can justify and put it in the contract.
- [ ] **Minors.** If any users are under 18, children's-data rules (parental consent) apply. Ask
      your lawyer whether that affects you.
- [ ] **Offboarding.** When a college leaves, deactivate it (instant), then delete its data on
      request (superuser: delete users/trips/buses/routes, then the organization).

## 5. Sales kit

- **Live demo:** `python manage.py seed_demo --slug demo --force` then
  `python manage.py simulate_trip --org demo`. A bus moves on the map and the student's arrival
  estimate counts down.
- **Onboarding** takes about 1 hour per college: `create_organization` → they add routes and stops
  → CSV import of students → hand out the driver app.
- **Pricing levers** already in the product: per-college `max_buses` (plan limit, enforced) and
  instant suspension (`is_active`).

## 6. Roadmap ideas (not built yet)

Ranked by how often colleges ask:

1. **Push notifications:** "Your bus is 5 minutes away" / "Bus delayed" (Firebase Cloud
   Messaging, plus a student app or PWA push).
2. **Parent accounts** linked to a student.
3. **Map-based stop and route editor** in the admin (instead of typing lat/lon).
4. **Reports:** on-time %, trips per bus, distance driven (data is already stored).
5. **Password reset by email/SMS** (needs an email/SMS provider).
6. **Per-college branding** (logo and colours on the login page and app).
7. **Languages:** Telugu, Hindi and others for the student page.
8. **SSO** with the college's Google Workspace / Microsoft accounts.
