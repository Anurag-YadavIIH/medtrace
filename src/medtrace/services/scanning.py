"""Pharmacist workflow: resolve a scanned sticker, receive stock, dispense to a patient."""

from __future__ import annotations

import enum
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from medtrace.db import transaction
from medtrace.domain.errors import ConflictError, DomainError, ExpiredError, RecalledError
from medtrace.domain.models import Dispense, Pack, PackStatus, ScanEventType
from medtrace.repositories import EventRepository, PackRepository
from medtrace.services import audit
from medtrace.services.qr import QrSigner, StickerData, parse_scan

NEAR_EXPIRY = timedelta(days=90)
Clock = Callable[[], date]


class AlertLevel(enum.StrEnum):
    DANGER = "danger"
    WARNING = "warning"
    OK = "ok"


@dataclass(frozen=True, slots=True)
class Alert:
    level: AlertLevel
    message: str


@dataclass(frozen=True, slots=True)
class PackView:
    """A pack plus the alerts a human should see before acting on it."""

    pack: Pack
    alerts: list[Alert] = field(default_factory=list)
    # Fields decoded from a signed sticker; None when the pack ID was typed by hand.
    decoded: StickerData | None = None

    @property
    def can_dispense(self) -> bool:
        return self.pack.status is PackStatus.RECEIVED and not any(
            a.level is AlertLevel.DANGER for a in self.alerts
        )

    @property
    def can_receive(self) -> bool:
        return self.pack.status is PackStatus.CREATED and not self.pack.batch.is_recalled


def assess(pack: Pack, today: date, *, for_patient: bool = False) -> list[Alert]:
    """Safety checks shown on every scan, most severe first.

    Patients hold dispensed packs by definition, so that check is staff-only.
    """
    batch = pack.batch
    alerts: list[Alert] = []
    if batch.recall is not None:
        alerts.append(
            Alert(AlertLevel.DANGER, f"RECALLED: {batch.recall.reason} ({batch.recall.source})")
        )
    if batch.is_expired(today):
        alerts.append(Alert(AlertLevel.DANGER, f"EXPIRED on {batch.expiry_date:%d %b %Y}"))
    elif batch.expiry_date - today <= NEAR_EXPIRY:
        alerts.append(Alert(AlertLevel.WARNING, f"Expires soon: {batch.expiry_date:%d %b %Y}"))
    if pack.status is PackStatus.DISPENSED and not for_patient:
        alerts.append(Alert(AlertLevel.WARNING, "Already dispensed. Is this sticker a copy?"))
    if not alerts:
        alerts.append(Alert(AlertLevel.OK, "No safety issues found for this batch."))
    return alerts


class ScanService:
    def __init__(self, session: Session, signer: QrSigner, clock: Clock = date.today) -> None:
        self._session = session
        self._signer = signer
        self._clock = clock
        self._packs = PackRepository(session)
        self._events = EventRepository(session)

    def resolve(self, raw: str) -> PackView:
        """Turn raw scanner text into a verified pack. Raises on fakes or unknown IDs."""
        code = parse_scan(raw)
        pack = self._packs.get_by_uid(code.uid)
        decoded = self._signer.verify(code, pack.batch)
        return PackView(pack=pack, alerts=assess(pack, self._clock()), decoded=decoded)

    def view(self, uid: str) -> PackView:
        pack = self._packs.get_by_uid(uid)
        return PackView(pack=pack, alerts=assess(pack, self._clock()))

    def receive(self, uid: str, actor: str) -> Pack:
        with transaction(self._session):
            pack = self._packs.get_by_uid(uid)
            if pack.batch.is_recalled:
                raise RecalledError(f"Batch {pack.batch.batch_no} is recalled. Do not stock it.")
            pack.transition_to(PackStatus.RECEIVED)
            audit.record(self._events, pack, ScanEventType.RECEIVED, actor)
        return pack

    def dispense(self, uid: str, patient_ref: str, actor: str) -> Pack:
        pack = self._packs.get_by_uid(uid)
        try:
            self._check_dispensable(pack)
        except DomainError as exc:
            # Log the refused attempt in its own transaction, then surface the error.
            with transaction(self._session):
                audit.record(self._events, pack, ScanEventType.BLOCKED, actor, exc.message)
            raise

        try:
            with transaction(self._session):
                pack.transition_to(PackStatus.DISPENSED)
                self._session.add(Dispense(pack=pack, patient_ref=patient_ref))
                audit.record(self._events, pack, ScanEventType.DISPENSED, actor, patient_ref)
                self._session.flush()
        except IntegrityError as exc:  # pragma: no cover - needs two concurrent counters
            raise ConflictError(f"Pack {uid} was dispensed at another counter.") from exc
        return pack

    def _check_dispensable(self, pack: Pack) -> None:
        batch = pack.batch
        if batch.recall is not None:
            raise RecalledError(f"Batch {batch.batch_no} is recalled: {batch.recall.reason}")
        if batch.is_expired(self._clock()):
            raise ExpiredError(f"Batch {batch.batch_no} expired on {batch.expiry_date}.")
        # Status rules (not received yet, already dispensed) come from the state machine.
        pack.ensure_can_transition_to(PackStatus.DISPENSED)
