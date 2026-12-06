# ADR 002 — Defer authentication for the MVP demo (single demo user)

**Status:** Accepted · **Date:** 2026-12-02 · **Amends:** PRD v0.4 (FR-001, FR-115, NFR-05, AT-09, §8.4), TDD §1, §4, §8–10, §12–13, Implementation Plan M1/M3/M8/M9, AGENTS.md

## Context

The PRD and technical design require OIDC sign-in (Authorization Code + PKCE), cookie sessions,
CSRF protection and per-user isolation, and the plan makes choosing an OIDC provider a decision
gate for M1. The project is being built as an **MVP demo** run by its author. Picking and
integrating an identity provider adds setup and moving parts that the demo does not need.

## Decision

1. **No authentication in the MVP demo.** No OIDC, login/logout, session cookies or
   `SESSION_SECRET`. FR-001 (accounts, sign-in) and AT-09 (cross-user access tests) are
   **deferred**, not deleted.
2. **Single implicit demo user.** M1 seeds one `users` row (the demo user) in a migration. A single
   FastAPI dependency, `get_current_user()`, returns it for every request.
3. **Keep the multi-user shape so auth can be added later without data migration:**
   - `users`, `profiles` and every `owner_user_id` column stay. `users.oidc_issuer`/`oidc_subject`
     become nullable (null for the demo user).
   - Repositories still filter by `owner_user_id` using the user from `get_current_user()`.
   - API paths stay as specified, including `GET /api/v1/me` and `PATCH /api/v1/me/preferences`,
     which return or update the demo user's profile.
   Adding real auth later means replacing `get_current_user()` and adding the login routes and
   cross-user tests (see "Re-enabling authentication").
4. **Protections that are kept**, because they don't depend on identity:
   - Provider keys stay server-side only, and the browser-bundle secret scan stays (FR-115, NFR-10).
   - Mutating `/api/v1` requests must carry an `Origin` header listed in `ALLOWED_ORIGINS`
     (amended in M1: `SITE_ADDRESS` is Caddy's site name, not the browser origin, e.g. `http://localhost`
     vs `http://localhost:8080`; production requires `https://` origins). Otherwise
     any web page open in the same browser could POST to a localhost demo.
   - Upload size/type/duration limits, `MAX_SESSION_SPEND_USD`, random audio object keys,
     no transcript/audio in logs, and disclosure of external processors before the first
     recording (FR-101).
5. **Deployment posture:** the demo is meant for `localhost` or a private network. Anyone who can
   reach the URL can use the app, see all sessions, and spend the configured provider budget.
   If it must be reachable from the internet, put it behind Caddy `basic_auth` (see
   `docs/DEPLOYMENT.md`). That is only a shared gate, not per-user isolation.

## Consequences

- M1 shrinks to: demo user + profile preferences + session lifecycle. Its OIDC decision gate is
  removed.
- Owner-isolation tests (AT-09, the "cross-user access denial" minimum in AGENTS.md) are not
  required while auth is deferred. Ownership filtering still exists in code but is not
  security-tested.
- `APP_ENV=production` no longer requires OIDC settings or `SESSION_SECRET`. It still forbids fake
  providers and requires a key for each inference role.
- The product must not be offered to multiple real users, or presented as private, until auth is
  re-enabled.

## Re-enabling authentication (future)

1. Write a new ADR choosing an OIDC provider and recording callback URLs and cookie/CSRF settings.
2. Implement TDD §9 "Authentication" as originally specified (Authorization Code + PKCE, HttpOnly
   `Secure; SameSite=Lax` session cookie, CSRF token on mutations, logout).
3. Replace `get_current_user()`. Make `oidc_issuer`/`oidc_subject` required for new users and
   decide whether the demo user's data is migrated to a real account or deleted.
4. Restore FR-001, NFR-05 and AT-09 as P0 and add the two-identity access-control test suite.
