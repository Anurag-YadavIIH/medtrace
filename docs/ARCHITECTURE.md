# MedTrace: System Design

QR-based medicine tracking for a clinic and its pharmacy. Stock is typed in once at the
clinic, a signed QR sticker is printed for every pack, pharmacists scan instead of typing,
recalled batches can be traced to the exact packs and patients, and patients scan the same
sticker with a phone camera to read about their medicine.

## 1. Requirements

### Functional

| # | Requirement |
|---|---|
| F1 | Clinic staff enter a stock receipt once: medicine, batch no., mfg date, expiry, MRP, units per pack, number of packs. |
| F2 | Staff review the entry before saving, because a typo would be printed on every sticker. |
| F3 | The system creates one record per pack and prints one QR sticker per pack. Damaged stickers can be reprinted with the same pack ID. |
| F4 | Pharmacists scan a sticker (phone camera or USB scanner) to receive stock and to dispense it. Batch no. and expiry are filled in automatically. |
| F5 | Dispensing links the pack to a pseudonymous patient reference (OPD or prescription no.). |
| F6 | Dispensing is blocked for expired, recalled or already dispensed packs. |
| F7 | An admin records a recall for a batch. The system quarantines every pack still in stock and lists every dispensed pack with its patient reference. |
| F8 | Anyone can scan a sticker to open a public page with uses, dosage, side effects, warnings, expiry and recall status. No patient data is shown. |
| F9 | Every state change is written to an audit log. |

### Non-functional

| Concern | Target for a single clinic | Notes |
|---|---|---|
| Scale | ~50 to 500 packs a day, a few staff | One small server is plenty. |
| Latency | Scan to result under 300 ms | Single indexed lookup by pack UID. |
| Availability | Clinic hours | Batch no. and expiry are inside the QR, so a pharmacy can still read them if the server is down. |
| Integrity | Stickers cannot be forged by guessing | Pack UIDs are random and every QR carries an HMAC signature. |
| Privacy | Minimal personal data | Only a pseudonymous patient ref is stored. Public pages never show it. Aligns with India's DPDP Act 2023 data minimisation principle. |

### Constraints

Small team, student project timeline, Python skills. Must run on a laptop for a demo and in
Docker for deployment.

## 2. High-level design

```
 Clinic staff            Pharmacist                 Patient
     |                       |                         |
     | stock entry           | scan / receive /        | phone camera
     | + print stickers      | dispense                | (no login)
     v                       v                         v
 +---------------------------------------------------------------+
 |                    FastAPI application                        |
 |  web/ (Jinja pages)          api/v1 (JSON REST)               |
 |            \                     /                            |
 |             +---- services/ ----+   <- business rules         |
 |             | stock | scanning | recalls | qr (sign, render)  |
 |             +--------- repositories ---------+                |
 +-----------------------------|---------------------------------+
                               v
                 SQLite (dev)  /  PostgreSQL (prod)
```

A **modular monolith** (see ADR 0003): one deployable app, split into layers with one-way
dependencies.

```
web, api  ->  services  ->  repositories  ->  domain models
                 |
                 +-> qr (pure functions, no DB)
```

Routes never touch the database directly. Services hold all business rules and raise domain
errors. The API maps domain errors to HTTP status codes in one place.

## 3. Deep dive

### 3.1 Data model

```
medicines 1---* batches 1---* packs 1---0..1 dispenses
                   |              |
                   1              *
                   |              |
                   0..1 recalls   scan_events (audit log)
```

| Table | Key columns | Constraints |
|---|---|---|
| medicines | brand_name, generic_name, strength, form, manufacturer, uses, dosage, side_effects, warnings, info_source | unique(brand_name, strength, form) |
| batches | medicine_id, batch_no, mfg_date, expiry_date, mrp_paise, units_per_pack | unique(medicine_id, batch_no); expiry > mfg |
| packs | uid, batch_id, status, print_count | uid unique and indexed |
| dispenses | pack_id, patient_ref, dispensed_at | pack_id unique (a pack can be dispensed only once) |
| recalls | batch_id, reason, source, created_at | batch_id unique |
| scan_events | pack_id, event, actor, note, created_at | append-only |

Money is stored as integer paise (`mrp_paise`) to avoid floating point rounding.

### 3.2 Pack lifecycle

```
            receive             dispense
 CREATED ------------> RECEIVED ----------> DISPENSED
    |                     |
    | recall              | recall
    v                     v
 QUARANTINED <------------+
```

Transitions are defined in one table (`ALLOWED_TRANSITIONS`) and checked in one function, so
an illegal move like CREATED to DISPENSED is impossible from any entry point.

### 3.3 QR payload (ADR 0001)

```
https://<host>/p/<uid>?d=<payload>&s=<signature>
payload   = base64url("batch|mfgYYMM|expYYMM|mrp_paise|units")
signature = HMAC-SHA256(key, "uid|payload"), first 10 base32 characters
```

* `uid`: 10 character random Crockford base32 ID (50 bits), so pages cannot be enumerated.
* `d`: every billing field, so a pharmacy can fill its bill even offline.
* `s`: any changed field, or a payload copied onto another pack ID, fails verification.
* A plain URL: any phone camera opens it. A signed-in staff phone sees the pharmacist screen,
  everyone else the patient page.

About 100 characters: QR version 6 at medium error correction, about 0.5 mm per module on a
22 mm code. A test keeps it at version 6 or below.

### 3.3a Staff sign-in

One shared staff PIN (prototype) sets a signed, HTTP-only session cookie (SameSite=Lax,
Secure on https, 12 hours). All stock, scan, recall, medicine and API routes require it; the
API also accepts the PIN in an `X-Staff-Pin` header for scripts. Patient pages need nothing.

### 3.3b Medicine information

Staff can pre-fill a medicine's patient text from the U.S. FDA label via openFDA (Indian
generic names mapped to U.S. names). A pharmacist edits and saves it under their name; the
patient page shows the source, the reviewer, the date and a DailyMed link.

### 3.4 Key flows

**Stock entry (F1 to F3)**
1. Staff fill the form. The server validates it and renders a review page (nothing saved).
2. On confirm, one transaction creates or reuses the medicine and batch, creates N packs with
   fresh UIDs and writes a `created` audit event for each pack.
3. Staff are redirected to a printable sticker sheet (CSS sized for 38 x 25 mm labels).

**Scan and dispense (F4 to F6)**
1. The scan page accepts camera input or a USB scanner, which types the URL followed by Enter.
2. The UID is extracted, the signature verified, and the pack loaded with batch and recall
   info.
3. Receive or dispense goes through the state machine. Dispensing checks recall and expiry
   first, then inserts the dispense row. The unique constraint on `pack_id` stops a double
   dispense even if two counters scan at once.

**Recall (F7)**
1. Admin picks a batch and enters the reason and source (for example, "CDSCO NSQ alert,
   Oct 2026").
2. One transaction inserts the recall, moves every CREATED or RECEIVED pack to QUARANTINED
   and logs it.
3. The impact report lists quarantined packs and dispensed packs with patient references and
   dates, so the clinic can contact those patients.
4. Patient pages for that batch show a red "do not use" banner from then on.

### 3.5 API (v1)

| Method | Path | Purpose |
|---|---|---|
| GET | /api/v1/medicines | List medicines |
| POST | /api/v1/stock-entries | Create batch and packs, returns pack UIDs and QR URLs |
| GET | /api/v1/packs/{uid} | Pack details with batch, medicine, recall |
| POST | /api/v1/scans | Resolve raw scanned text (URL or UID) and verify signature |
| POST | /api/v1/packs/{uid}/receive | Mark received |
| POST | /api/v1/packs/{uid}/dispense | Dispense to a patient ref |
| POST | /api/v1/recalls | Recall a batch, returns the impact report |
| GET | /api/v1/recalls/{id}/impact | Impact report |
| GET | /health | Liveness check |

Errors use one shape: `{"error": {"code": "pack_recalled", "message": "..."}}` with status
404, 409 or 422.

### 3.6 Error handling

| Domain error | HTTP | Example |
|---|---|---|
| NotFoundError | 404 | Unknown pack UID |
| InvalidTransitionError | 409 | Dispensing a pack that was never received |
| RecalledError | 409 | Dispensing a recalled batch |
| ExpiredError | 409 | Dispensing after expiry |
| SignatureError | 422 | Forged or altered sticker |
| ValidationError | 422 | Expiry before mfg date |

## 3.7 Hosting (ADR 0004)

Laptop: SQLite, `python -m medtrace --lan`. Live demo: Vercel runs the app as one function
from `index.py`, with Neon Postgres from the Vercel Marketplace for shared, real-time data.
Render remains an option through `render.yaml`.

## 4. Scale and reliability

* One clinic generates a few thousand rows a month. A single PostgreSQL instance handles
  millions of packs; the hot query is an indexed lookup by UID.
* Horizontal scaling is possible because the app is stateless (signing key comes from the
  environment). Put two app containers behind a load balancer if needed.
* Back up PostgreSQL daily. The audit log makes it possible to rebuild who did what.
* Monitoring: `/health` for uptime checks; count of signature failures and blocked dispenses
  is worth alerting on, since a spike suggests counterfeit stickers.

## 5. Trade-offs

| Decision | Chosen | Alternative | Why |
|---|---|---|---|
| Architecture | Modular monolith | Microservices | One team, one clinic. Services add network and deploy cost with no benefit yet. |
| QR content | Signed URL with batch and expiry | Opaque ID only | Works offline for batch reading and opens on any phone. Costs a slightly denser QR. |
| QR content | Signed URL | Full JSON of all fields | JSON makes a dense code that fails at 25 mm and cannot open a web page. |
| Granularity | One QR per pack | One QR per batch | Per pack allows patient-level recall tracing and stops reuse. Costs more stickers. |
| Frontend | Server-rendered Jinja + small JS | React SPA | Fewer moving parts and works on low-end devices. Revisit if the UI grows. |
| Database | SQLite dev, PostgreSQL prod via SQLAlchemy | PostgreSQL only | Zero-setup demo, same code in production. |
| Medicine info | Curated table reviewed by a pharmacist | Live government API | No public API for usage and side effects was found. CDSCO recall/NSQ lists come out as monthly PDFs. |

## 6. Manufacturer QR codes (Schedule H2)

Under the Drugs Rules 1945 (G.S.R. 823(E), 2022), the top 300 brands must carry a
manufacturer QR code, and a June 2026 amendment extends this in phases to vaccines,
antimicrobials, anti-cancer and NDPS drugs. Our sticker sits alongside that code. A future
version should read the manufacturer code at stock entry to pre-fill the form.

## 7. What to revisit as it grows

1. **Per-user auth and roles**: replace the shared PIN with clinic, pharmacist and admin logins with the
   actor recorded on every audit event, plus CSRF tokens on all forms. Today the actor is a
   free-text field.
2. **Migrations**: add Alembic before the first production schema change.
3. **Recall import**: parse CDSCO monthly NSQ PDFs and match batches automatically.
4. **Manufacturer QR pre-fill** at stock entry (section 6).
5. **Multi-clinic**: add `clinic_id` to batches and packs, with row-level access rules.
6. **Patient notification**: SMS to patients of recalled batches, behind consent.
7. **Key rotation**: support several signing keys with a key ID in the URL.
