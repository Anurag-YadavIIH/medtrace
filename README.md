# MedTrace

A web app that puts a signed QR sticker on every medicine pack, so pharmacists scan instead of typing, recalled batches can be traced to patients, and patients can read checked information about their medicine with a phone camera.

> **Prototype, not for clinical use.** Demo medicine text is sample content. Before real use, every medicine's information must be filled from the official label and checked by a pharmacist on the Medicines page.

## At a glance

- **What:** Clinic staff type in each stock delivery once and print one small QR sticker per pack. A signed-in pharmacist scans it with a phone camera to receive and dispense. Anyone else who scans the same sticker gets the patient page.
- **Problem:** Medicines are entered by hand at every step, batch numbers get missed, and when a batch is recalled nobody can tell which patients received it.
- **Result:** A working prototype covering stock entry, sticker printing, scanning with decoding, dispensing, batch recall with a patient report, and a patient page whose text comes from the official FDA label after pharmacist review. 62 automated tests pass with 98% coverage, and the full flow is checked against PostgreSQL.
- **How:** Each QR holds a URL with the pack ID, all billing fields encoded (batch, mfg, expiry, MRP, units) and an HMAC signature, at QR version 6 so it stays readable on a 25 mm sticker.
- **Built with:** Python, FastAPI, SQLAlchemy 2, PostgreSQL / SQLite, Pydantic, Jinja2, openFDA API, pytest, Ruff, mypy (strict), Docker, GitHub Actions, Vercel, Neon.

![Sticker sheet with 6 demo QR stickers](docs/images/labels.png)
*One stock entry prints one sticker per pack, each with its own ID, sized for 38 x 25 mm labels.*

## In plain words

When medicines arrive at a clinic, staff copy the name, batch number, dates and price from each box by hand. Pharmacists then copy the same details again into their billing system, and the batch number is often skipped. A batch number is the code a manufacturer gives one production run. When a regulator such as CDSCO finds a bad batch, it is recalled, and a clinic without batch records cannot find the affected packs or the patients who took them home. MedTrace types the details once and prints them into a QR sticker that every later step simply scans.

## What it does

**Stock entry and stickers.** One form per delivery, then a review screen, because a typo would end up on every sticker. On confirm, the app creates one record per physical pack and opens a printable sticker sheet. Damaged stickers can be reprinted with the same pack ID.

**Pharmacist scanning, including on a phone.** A pharmacist signs in once with the staff PIN. After that, pointing the phone's normal camera at any sticker opens the pharmacist screen, with the billing fields decoded from the QR and the signature checked. The scan page also takes a USB scanner or the in-browser camera. Receive and dispense go through a fixed lifecycle, and dispensing records an OPD or prescription number, never a name.

<img src="docs/images/pharmacist_scan.png" width="300" alt="Pharmacist screen after scanning: signature verified, fields decoded from the sticker">

**Reliable patient information.** On the Medicines page, staff press "Fill from official FDA label": the app looks up the U.S. FDA label through openFDA (Indian names such as paracetamol are matched to U.S. names), a pharmacist edits and saves it with their name, and the patient page then shows who checked it, when, and a link to the official label on DailyMed.

<img src="docs/images/patient.png" width="260" alt="Patient page on a phone with uses, dosage, side effects, warnings and source">

**Recalls.** Record a batch from a CDSCO alert and every pack still in stock is quarantined at once. The report lists every patient reference that received the batch, and patient pages for it show "Do not use this medicine".

![Recall impact report](docs/images/recall.png)

## Run it on your laptop

Requires Python 3.11 or newer.

**Windows (PowerShell)**

```powershell
git clone https://github.com/Anurag-YadavIIH/medtrace
cd medtrace
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m medtrace --lan
```

**macOS or Linux**

```bash
git clone https://github.com/Anurag-YadavIIH/medtrace
cd medtrace
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m medtrace --lan
```

Open the address it prints (for example `http://192.168.1.5:8000`) and sign in with PIN `1234`. With `--lan`, phones on the same Wi-Fi can open it too, and every QR points at your laptop, so the phone camera opens the stickers. Without `--lan` it runs at `http://localhost:8000` for your laptop only. If Windows asks about the firewall, allow access on private networks.

## Live on Vercel (real time, free)

1. Go to [vercel.com/new](https://vercel.com/new), import `Anurag-YadavIIH/medtrace` and click **Deploy**. Vercel finds `index.py` by itself.
2. The first visit shows a "MedTrace needs setting up" page. That is expected.
3. In the project, open **Storage**, add **Neon** (free plan) and connect it to the project. This sets `DATABASE_URL`, so every phone sees the same live data.
4. In **Settings > Environment Variables** add `MEDTRACE_SIGNING_KEY` and `MEDTRACE_SESSION_SECRET` (long random text each) and `MEDTRACE_STAFF_PIN` (a PIN only staff know).
5. **Deployments > Redeploy**. Open the `.vercel.app` address and sign in.

The address goes inside every QR automatically. Keep the signing key safe: if it changes, printed stickers stop verifying. Demo stock (`PCM-DEMO-01`, `AMX-DEMO-02`, pack IDs from `DEM0000001`) is created on first start. Follow [docs/DEMO.md](docs/DEMO.md) for a 10-minute walkthrough.

[render.yaml](render.yaml) still deploys the same app to Render if you prefer it, but its free server sleeps and resets its data.

## Why you can trust it

62 tests cover the business rules at the service layer and every page and endpoint over HTTP, with 98% line and branch coverage enforced at 85% minimum ([tests/](tests/)). They include stickers with any field changed, forged signatures, genuine stickers moved to another batch, dispensing before receiving or twice, expired and recalled stock, sign-in and safe redirects, the openFDA lookup (with a fake server), and a check that the patient page never shows patient data. `mypy --strict` and Ruff pass, and CI runs the same checks. I decoded a printed demo sticker with OpenCV's QR reader and it opened the pharmacist screen.

## Worth a closer look

**One sticker, two audiences.** The same URL shows the pharmacist screen to a signed-in phone and the patient page to everyone else, so pharmacists need no special scanner app. See [web/routes.py](src/medtrace/web/routes.py) (`sticker_page`).

**Encoded and signed payload.** Billing fields are base64url-encoded in the QR for offline reading, and an HMAC over the pack ID and payload catches any change. Trade-offs in [ADR 0001](docs/adr/0001-signed-url-qr-payload.md).

**Human in the loop for medical text.** The FDA label only pre-fills the form. Nothing reaches patients until a pharmacist saves it under their name, because openFDA itself warns against relying on its data without review.

**One QR per pack** makes patient-level recall tracing possible ([ADR 0002](docs/adr/0002-one-qr-per-pack.md)), and a **state machine** in [domain/models.py](src/medtrace/domain/models.py) stops illegal moves like dispensing a pack never received.

## Repository map

| Path | What it holds |
|---|---|
| `src/medtrace/domain/` | ORM models, pack state machine, domain errors |
| `src/medtrace/services/` | Stock entry, scanning, recalls, QR encoding and signing, FDA label lookup |
| `src/medtrace/auth.py` | Staff PIN sign-in and session |
| `src/medtrace/api/v1.py` | JSON REST API (staff only) |
| `src/medtrace/web/` | Pages, templates and sticker CSS |
| `tests/` | Service, QR, label lookup and HTTP tests |
| `docs/` | Architecture, decision records, demo script |
| `index.py`, `vercel.json` | Vercel entrypoint and function settings |
| `render.yaml` | Optional Render deploy |

## Status and limitations

Working: everything above, on SQLite and PostgreSQL, on a laptop, Vercel or Render.

Not done yet:
- One shared staff PIN, not per-user logins and roles.
- Tables are created at startup; Alembic migrations are needed before production.
- Recalls are entered by hand; CDSCO publishes them as monthly PDFs.
- The official-label lookup uses U.S. FDA labels. Indian brand-specific inserts still need to be entered from the pack.
- Signing key rotation is not built.

## How this was built

Written with help from Claude, an AI coding assistant, following the project requirements and the rules in [CLAUDE.md](CLAUDE.md).

## Credits and licence

QR codes: [segno](https://github.com/heuer/segno). Browser camera scanner: [html5-qrcode](https://github.com/mebjas/html5-qrcode). Drug labels: [openFDA](https://open.fda.gov/), which states its data should not be relied on for medical decisions without review. Recall workflow modelled on CDSCO's monthly "Not of Standard Quality" alerts.

No licence has been chosen yet.
