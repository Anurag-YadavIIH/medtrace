# CLAUDE.md: working rules for this repo

Read `docs/ARCHITECTURE.md` before changing behaviour. Record any new significant decision as
an ADR in `docs/adr/`.

## Commands

- `make check` runs lint, strict type check and tests. It must pass before every commit.
- `make format` auto-fixes style. `make run` starts the app on http://localhost:8000.

## Architecture rules

- Layers depend one way only: `web`, `api` -> `services` -> `repositories` -> `domain`.
- Routes stay thin: parse input, call one service method, shape the output. No SQL and no
  business rules in routes or templates.
- All business rules live in `services/`. All SQL lives in `repositories.py`.
- `services/qr.py` stays pure: no database, no request objects.
- Pack status changes only through `Pack.transition_to()`. Add new states to
  `ALLOWED_TRANSITIONS`, never with ad hoc `if` checks.
- Every state change writes an audit event with `services.audit.record()`.
- Writes happen inside `with transaction(session):` so they commit or roll back as a unit.
- Services raise domain errors from `domain/errors.py`. Map new error types to HTTP codes in
  `http_errors.py` only.

## Code style

- Python 3.11+, full type hints, `mypy --strict` clean. No `Any` unless unavoidable.
- Ruff is the formatter and linter (line length 100). Do not disable a rule without a comment
  saying why.
- Money is integer paise (`mrp_paise`). Never use float for money.
- Dates come from an injected clock (`Clock`), never `date.today()` inside business logic, so
  tests can freeze time.
- Small functions with one job. Name things after the domain: pack, batch, recall, dispense.
- No asserts in application code; raise a domain error instead.
- Docstrings say why, not what the code obviously does.

## Testing

- Every rule gets a service-level test in `tests/test_services.py`.
- Every endpoint or page gets an HTTP test in `tests/test_http.py`.
- Bug fix = failing test first, then the fix.
- Coverage must stay at or above 85%.

## Privacy and safety

- Store only a pseudonymous patient reference (OPD or prescription no.). Never names, phone
  numbers or diagnoses.
- The public patient page (`/p/{uid}`) must never show patient data. A test guards this.
- Medicine info shown to patients must come from the approved package insert and be reviewed by
  a pharmacist. The seed text is demo-only.
- Never log or commit `MEDTRACE_SIGNING_KEY`.

## Writing style for docs and UI text

- Plain, short sentences. No em dashes.
