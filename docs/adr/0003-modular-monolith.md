# ADR 0003: Layered modular monolith

**Status:** Accepted

## Context

A small team builds this for one clinic first. The code should stay easy to test and change,
and it should be possible to split it later.

## Decision

One FastAPI app with strict layers: `web` and `api` call `services`, services call
`repositories`, repositories use the ORM models. QR signing and rendering are pure functions
with no database access. Business rules live only in services.

## Consequences

* Services are unit-tested with an in-memory database, without HTTP.
* The JSON API and the HTML pages share the same rules, so they cannot drift apart.
* If a part needs to scale on its own later (for example the public patient pages), the service
  boundary is already where the split would go.
