# ADR 0001: Encoded, signed URL as the QR payload

**Status:** Accepted (revised: payload now carries every billing field)

## Context

One sticker must serve two readers: a pharmacist who needs batch no., dates, MRP and units
for billing, and a patient with an ordinary phone camera who needs medicine information.
Stickers are small (about 25 mm), and forged or altered stickers must be detectable. The
original notes asked for the details to be encoded in the QR and decoded at the pharmacy.

## Options

1. **Opaque ID only** (`/p/AB12CD34EF`). Smallest code, but useless when the server is down
   and gives no tamper check.
2. **Full JSON of all fields.** Readable offline, but dense, and a phone camera shows raw
   text instead of opening a page.
3. **URL with the pack ID, an encoded payload and an HMAC signature.**

## Decision

Option 3:

```
https://<host>/p/<uid>?d=<payload>&s=<signature>
payload   = base64url("batch|mfgYYMM|expYYMM|mrp_paise|units")
signature = first 10 chars of base32(HMAC-SHA256(key, "uid|payload"))
```

* Any phone camera opens the URL. A signed-in pharmacist gets the pharmacist screen with the
  decoded fields; everyone else gets the patient page.
* The pharmacy can decode all billing fields offline.
* Changing any field, or copying a payload onto another pack ID, breaks the signature.
* A typical URL is about 100 characters: QR version 6 (41 x 41 modules), about 0.5 mm per
  module on a 22 mm code, which phone cameras read easily. A test keeps it at version 6 or
  below.

## Consequences

* Base64 is encoding, not encryption: the fields are readable by anyone, which is fine
  because they are already printed on the pack. The signature is what stops fakes.
* The signing key must be kept secret and backed up. Losing it means old stickers cannot be
  verified. Key rotation (a key ID in the URL) is future work.
* Changing the host name invalidates printed URLs, so pick a stable domain before printing at
  scale.
