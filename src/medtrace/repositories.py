"""Data access. The only module (besides models) that builds SQL queries."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from medtrace.domain.errors import NotFoundError
from medtrace.domain.models import Batch, Medicine, Pack, Recall, ScanEvent


class MedicineRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, medicine_id: int) -> Medicine:
        medicine = self._s.get(Medicine, medicine_id)
        if medicine is None:
            raise NotFoundError(f"Medicine {medicine_id} not found.")
        return medicine

    def find(self, brand_name: str, strength: str, form: str) -> Medicine | None:
        stmt = select(Medicine).where(
            Medicine.brand_name == brand_name,
            Medicine.strength == strength,
            Medicine.form == form,
        )
        return self._s.scalars(stmt).first()

    def list_all(self) -> Sequence[Medicine]:
        return self._s.scalars(select(Medicine).order_by(Medicine.brand_name)).all()

    def add(self, medicine: Medicine) -> Medicine:
        self._s.add(medicine)
        self._s.flush()
        return medicine


class BatchRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, batch_id: int) -> Batch:
        stmt = (
            select(Batch)
            .where(Batch.id == batch_id)
            .options(joinedload(Batch.medicine), joinedload(Batch.recall))
        )
        batch = self._s.scalars(stmt).first()
        if batch is None:
            raise NotFoundError(f"Batch {batch_id} not found.")
        return batch

    def find(self, medicine_id: int, batch_no: str) -> Batch | None:
        stmt = select(Batch).where(Batch.medicine_id == medicine_id, Batch.batch_no == batch_no)
        return self._s.scalars(stmt).first()

    def list_recent(self, limit: int = 100) -> Sequence[Batch]:
        stmt = (
            select(Batch)
            .options(joinedload(Batch.medicine), joinedload(Batch.recall))
            .order_by(Batch.created_at.desc(), Batch.id.desc())
            .limit(limit)
        )
        return self._s.scalars(stmt).unique().all()

    def add(self, batch: Batch) -> Batch:
        self._s.add(batch)
        self._s.flush()
        return batch


class PackRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get_by_uid(self, uid: str) -> Pack:
        stmt = (
            select(Pack)
            .where(Pack.uid == uid)
            .options(
                joinedload(Pack.batch).joinedload(Batch.medicine),
                joinedload(Pack.batch).joinedload(Batch.recall),
                joinedload(Pack.dispense),
            )
        )
        pack = self._s.scalars(stmt).first()
        if pack is None:
            raise NotFoundError(f"No pack with ID {uid}.")
        return pack

    def uid_exists(self, uid: str) -> bool:
        return self._s.scalar(select(Pack.id).where(Pack.uid == uid)) is not None

    def for_batch(self, batch_id: int) -> Sequence[Pack]:
        stmt = (
            select(Pack)
            .where(Pack.batch_id == batch_id)
            .options(selectinload(Pack.dispense))
            .order_by(Pack.id)
        )
        return self._s.scalars(stmt).all()

    def add_all(self, packs: Sequence[Pack]) -> None:
        self._s.add_all(packs)
        self._s.flush()


class RecallRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, recall_id: int) -> Recall:
        recall = self._s.get(Recall, recall_id)
        if recall is None:
            raise NotFoundError(f"Recall {recall_id} not found.")
        return recall

    def list_all(self) -> Sequence[Recall]:
        stmt = (
            select(Recall)
            .options(joinedload(Recall.batch).joinedload(Batch.medicine))
            .order_by(Recall.created_at.desc(), Recall.id.desc())
        )
        return self._s.scalars(stmt).all()

    def add(self, recall: Recall) -> Recall:
        self._s.add(recall)
        self._s.flush()
        return recall


class EventRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def add(self, event: ScanEvent) -> None:
        self._s.add(event)
