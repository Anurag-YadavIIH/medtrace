"""Stock entry at the clinic: create the batch, its packs and their stickers."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from medtrace.db import transaction
from medtrace.domain.errors import ConflictError
from medtrace.domain.models import Batch, Medicine, Pack, PackStatus, ScanEventType
from medtrace.repositories import (
    BatchRepository,
    EventRepository,
    MedicineRepository,
    PackRepository,
)
from medtrace.schemas import StockEntryIn
from medtrace.services import audit
from medtrace.services.qr import new_pack_uid

_MAX_UID_ATTEMPTS = 5


@dataclass(frozen=True, slots=True)
class StockEntryResult:
    batch: Batch
    packs: Sequence[Pack]


class StockService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._medicines = MedicineRepository(session)
        self._batches = BatchRepository(session)
        self._packs = PackRepository(session)
        self._events = EventRepository(session)

    def preview_medicine(self, entry: StockEntryIn) -> Medicine:
        """Return the medicine an entry refers to, without saving anything."""
        if entry.medicine_id is not None:
            return self._medicines.get(entry.medicine_id)
        return Medicine(**entry.require_new_medicine().model_dump())

    def create_entry(self, entry: StockEntryIn) -> StockEntryResult:
        """Create (or reuse) the medicine and batch, then one pack per physical pack."""
        with transaction(self._session):
            medicine = self._resolve_medicine(entry)
            batch = self._resolve_batch(medicine, entry)
            uids = self._unique_uids(entry.pack_count)
            packs = [Pack(uid=uid, batch=batch) for uid in uids]
            self._packs.add_all(packs)
            for pack in packs:
                audit.record(self._events, pack, ScanEventType.CREATED, entry.actor)
        return StockEntryResult(batch=batch, packs=packs)

    def record_reprint(self, uid: str, actor: str) -> Pack:
        """Reprint a damaged sticker. Same UID, so stock counts stay correct."""
        with transaction(self._session):
            pack = self._packs.get_by_uid(uid)
            if pack.status is PackStatus.DISPENSED:
                raise ConflictError("This pack was already dispensed; no reprint needed.")
            pack.print_count += 1
            audit.record(self._events, pack, ScanEventType.LABEL_REPRINTED, actor)
        return pack

    # ----- helpers -----

    def _resolve_medicine(self, entry: StockEntryIn) -> Medicine:
        if entry.medicine_id is not None:
            return self._medicines.get(entry.medicine_id)
        new = entry.require_new_medicine()
        existing = self._medicines.find(new.brand_name, new.strength, new.form)
        return existing or self._medicines.add(Medicine(**new.model_dump()))

    def _resolve_batch(self, medicine: Medicine, entry: StockEntryIn) -> Batch:
        existing = self._batches.find(medicine.id, entry.batch_no)
        if existing is None:
            return self._batches.add(
                Batch(
                    medicine=medicine,
                    batch_no=entry.batch_no,
                    mfg_date=entry.mfg_date,
                    expiry_date=entry.expiry_date,
                    mrp_paise=entry.mrp_paise,
                    units_per_pack=entry.units_per_pack,
                )
            )
        # Same batch arriving again: details must match what we already printed.
        if (existing.mfg_date, existing.expiry_date, existing.mrp_paise) != (
            entry.mfg_date,
            entry.expiry_date,
            entry.mrp_paise,
        ):
            raise ConflictError(
                f"Batch {entry.batch_no} already exists with different dates or MRP. "
                "Check the entry against the pack."
            )
        if existing.is_recalled:
            raise ConflictError(f"Batch {entry.batch_no} is recalled. Do not add stock.")
        return existing

    def _unique_uids(self, count: int) -> list[str]:
        """Generate ``count`` fresh UIDs, unique within the batch and the database."""
        uids: set[str] = set()
        attempts = 0
        while len(uids) < count:
            attempts += 1
            if attempts > count * _MAX_UID_ATTEMPTS:  # pragma: no cover - 50-bit space
                raise ConflictError("Could not generate unique pack IDs. Try again.")
            uid = new_pack_uid()
            if uid not in uids and not self._packs.uid_exists(uid):
                uids.add(uid)
        return sorted(uids)
