"""Batch recalls: quarantine stock and find affected patients."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy.orm import Session

from medtrace.db import transaction
from medtrace.domain.errors import ConflictError
from medtrace.domain.models import PackStatus, Recall, ScanEventType
from medtrace.repositories import (
    BatchRepository,
    EventRepository,
    PackRepository,
    RecallRepository,
)
from medtrace.schemas import BatchOut, ImpactItem, RecallImpactOut, RecallIn
from medtrace.services import audit

_QUARANTINABLE = frozenset({PackStatus.CREATED, PackStatus.RECEIVED})


class RecallService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._batches = BatchRepository(session)
        self._packs = PackRepository(session)
        self._recalls = RecallRepository(session)
        self._events = EventRepository(session)

    def recall_batch(self, data: RecallIn) -> Recall:
        """Record the recall and quarantine every pack not yet given to a patient."""
        with transaction(self._session):
            batch = self._batches.get(data.batch_id)
            if batch.recall is not None:
                raise ConflictError(f"Batch {batch.batch_no} is already recalled.")
            recall = self._recalls.add(Recall(batch=batch, reason=data.reason, source=data.source))
            for pack in self._packs.for_batch(batch.id):
                if pack.status in _QUARANTINABLE:
                    pack.transition_to(PackStatus.QUARANTINED)
                    audit.record(
                        self._events, pack, ScanEventType.QUARANTINED, data.actor, data.source
                    )
        return recall

    def impact(self, recall_id: int) -> RecallImpactOut:
        """Who and what is affected: packs pulled from stock and patients to contact."""
        recall = self._recalls.get(recall_id)
        packs = self._packs.for_batch(recall.batch_id)
        dispensed = [
            ImpactItem(
                uid=p.uid,
                status=p.status,
                patient_ref=p.dispense.patient_ref,
                dispensed_at=p.dispense.dispensed_at,
            )
            for p in packs
            if p.dispense is not None
        ]
        quarantined = [
            ImpactItem(uid=p.uid, status=p.status)
            for p in packs
            if p.status is PackStatus.QUARANTINED
        ]
        return RecallImpactOut(
            recall_id=recall.id,
            batch=BatchOut.model_validate(self._batches.get(recall.batch_id)),
            reason=recall.reason,
            source=recall.source,
            quarantined=quarantined,
            dispensed=dispensed,
        )

    def list_recalls(self) -> Sequence[Recall]:
        return self._recalls.list_all()
