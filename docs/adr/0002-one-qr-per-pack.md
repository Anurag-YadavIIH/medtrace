# ADR 0002: One QR per pack, not per batch

**Status:** Accepted

## Context

A recall is announced per batch, but the clinic needs to know which patients received the
recalled medicine.

## Decision

Every pack or strip gets its own record and UID. A batch of 7 packs prints 7 different
stickers.

## Consequences

* Dispensing can link a specific pack to a patient reference, so a recall report lists exactly
  who is affected.
* A pack can be dispensed only once (unique constraint), which also stops a copied sticker from
  being reused.
* More stickers to print and paste. A thermal label printer keeps this fast.
