# ADR 0004: Host the live demo on Vercel with Neon Postgres

**Status:** Accepted

## Context

The demo must work in real time from any phone: clinic staff, pharmacist and patient all see
the same data at once. The team already uses Vercel. Vercel runs a FastAPI app as one
serverless function, and its file system is read-only apart from a per-instance `/tmp`.

## Options

1. **SQLite on Vercel in `/tmp`.** No setup, but each instance has its own copy, so data
   differs between requests and disappears. Not real time.
2. **Vercel + Neon Postgres from the Vercel Marketplace.** Free plan, one click, and the
   integration sets `DATABASE_URL` for the project.
3. **Render with SQLite.** One server, so data is consistent, but it sleeps when idle and the
   database resets on restart.

## Decision

Option 2. The same code still runs on a laptop with SQLite and on Render (option 3) as a
fallback.

* `index.py` at the root exposes `app` for Vercel.
* Settings read `DATABASE_URL` and `VERCEL_PROJECT_PRODUCTION_URL` when our own variables are
  not set, and turn `postgres://` URLs into SQLAlchemy's `postgresql+psycopg://`.
* psycopg runs with prepared statements off, which is safe behind Neon's pooled connection.
* Tables and demo data are created on first start; two instances starting together are
  handled.
* On a public host the app refuses to run with the development secrets from the repository
  and shows a setup page listing what to set.

## Consequences

* Real time across phones, and no sleeping server: the first request after a quiet spell is a
  little slower while the function and database wake.
* Secrets (signing key, session secret, staff PIN) must be added by hand in Vercel, because
  Vercel has no "generate a value" option like Render's blueprint.
* Schema changes still need Alembic before production (see ARCHITECTURE section 7).
