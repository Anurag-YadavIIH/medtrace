# Demo script: MedTrace for a manager (10 minutes)

You need: the live link, the staff PIN, a laptop for the projector, and your phone.
Before the meeting, open the link once, sign in, and print or show the demo stickers from
**Dashboard > PCM-DEMO-01 > Stickers**. No internet at the venue? Run it on your laptop with
`python -m medtrace --lan` and keep the phone on the same Wi-Fi.

## 1. The problem (1 minute)

"Today every medicine is typed in by hand at the clinic, then typed again at the pharmacy.
Batch numbers get skipped. When CDSCO recalls a batch, we cannot tell which patients got it."

## 2. Clinic: type once, print stickers (2 minutes)

1. **Stock entry** > pick Paracetamol > batch `DEMO-LIVE`, dates, MRP, 3 packs > **Review**.
2. Point out the review screen: "a typo here would be on every sticker, so we check first".
3. **Confirm**: 3 stickers, one per pack, each with its own ID.

## 3. Pharmacist: scan instead of typing (3 minutes)

1. On your phone, open the link and sign in with the PIN once.
2. Open the phone's normal camera and point it at a sticker on the laptop screen.
3. The pharmacist screen opens: **Signature verified**, with batch, mfg, expiry, MRP and units
   decoded from the QR. "Nothing typed, nothing missed."
4. Tap **Receive into pharmacy stock**, then enter `OPD-2026-0142` and **Dispense**.
5. Scan the same sticker again: "Already dispensed. Is this sticker a copy?"

## 4. Patient: reliable information (2 minutes)

1. Sign out on the phone (or use a second phone) and scan the same sticker.
2. The patient page opens with uses, how to take, side effects and warnings, and where the
   text comes from. No patient data is shown.
3. On the laptop, **Medicines > Paracetamol > Fill from official FDA label**: the text comes
   from the U.S. FDA label, a pharmacist edits it, enters their name, and saves. The patient
   page now says who checked it and links to the official label.

## 5. Recall (2 minutes)

1. **Recalls** > choose `DEMO-LIVE` > reason "Not of standard quality: assay failure",
   source "CDSCO NSQ alert" > **Recall batch**.
2. The report shows the packs pulled from stock and **OPD-2026-0142** as the patient to call.
3. Scan the dispensed sticker as a patient: red **Do not use this medicine**.

## What to say about scaling up

* This demo runs on Vercel's free plan with a free Neon Postgres database: data is shared live
  across every phone. The first request after a quiet spell is a little slower.
* Commercial version: paid always-on server and managed PostgreSQL, a thermal label printer
  and USB scanners, per-user logins, and automatic import of CDSCO recall lists. See the cost
  estimate and `docs/ARCHITECTURE.md` section 7.
