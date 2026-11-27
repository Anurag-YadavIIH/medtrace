"""ORM models and the pack lifecycle state machine."""

from __future__ import annotations

import enum
from datetime import UTC, date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from medtrace.db import Base
from medtrace.domain.errors import InvalidTransitionError


def utcnow() -> datetime:
    return datetime.now(UTC)


class PackStatus(enum.StrEnum):
    CREATED = "created"  # sticker printed at the clinic
    RECEIVED = "received"  # scanned in by the pharmacist
    DISPENSED = "dispensed"  # given to a patient
    QUARANTINED = "quarantined"  # batch recalled while in stock


ALLOWED_TRANSITIONS: dict[PackStatus, frozenset[PackStatus]] = {
    PackStatus.CREATED: frozenset({PackStatus.RECEIVED, PackStatus.QUARANTINED}),
    PackStatus.RECEIVED: frozenset({PackStatus.DISPENSED, PackStatus.QUARANTINED}),
    PackStatus.DISPENSED: frozenset(),
    PackStatus.QUARANTINED: frozenset(),
}


class ScanEventType(enum.StrEnum):
    CREATED = "created"
    LABEL_REPRINTED = "label_reprinted"
    RECEIVED = "received"
    DISPENSED = "dispensed"
    QUARANTINED = "quarantined"
    BLOCKED = "blocked"  # a dispense attempt that a rule refused


class Medicine(Base):
    __tablename__ = "medicines"
    __table_args__ = (UniqueConstraint("brand_name", "strength", "form"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    brand_name: Mapped[str] = mapped_column(String(120))
    generic_name: Mapped[str] = mapped_column(String(160))
    strength: Mapped[str] = mapped_column(String(60))
    form: Mapped[str] = mapped_column(String(40))  # tablet, syrup, drops...
    manufacturer: Mapped[str] = mapped_column(String(160))
    uses: Mapped[str] = mapped_column(Text, default="")
    dosage: Mapped[str] = mapped_column(Text, default="")
    side_effects: Mapped[str] = mapped_column(Text, default="")
    warnings: Mapped[str] = mapped_column(Text, default="")
    info_source: Mapped[str] = mapped_column(String(255), default="")
    info_source_url: Mapped[str] = mapped_column(String(500), default="")
    info_reviewed_by: Mapped[str] = mapped_column(String(80), default="")
    info_reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )

    batches: Mapped[list[Batch]] = relationship(back_populates="medicine")

    @property
    def display_name(self) -> str:
        return f"{self.brand_name} {self.strength} {self.form}".strip()


class Batch(Base):
    __tablename__ = "batches"
    __table_args__ = (
        UniqueConstraint("medicine_id", "batch_no"),
        CheckConstraint("expiry_date > mfg_date", name="expiry_after_mfg"),
        CheckConstraint("mrp_paise >= 0", name="mrp_non_negative"),
        CheckConstraint("units_per_pack > 0", name="units_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), index=True)
    batch_no: Mapped[str] = mapped_column(String(40), index=True)
    mfg_date: Mapped[date] = mapped_column(Date)
    expiry_date: Mapped[date] = mapped_column(Date)
    mrp_paise: Mapped[int] = mapped_column(Integer)  # integer money, never float
    units_per_pack: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    medicine: Mapped[Medicine] = relationship(back_populates="batches")
    packs: Mapped[list[Pack]] = relationship(back_populates="batch")
    recall: Mapped[Recall | None] = relationship(back_populates="batch")

    @property
    def mrp_rupees(self) -> str:
        return f"{self.mrp_paise // 100}.{self.mrp_paise % 100:02d}"

    @property
    def is_recalled(self) -> bool:
        return self.recall is not None

    def is_expired(self, today: date) -> bool:
        return today > self.expiry_date


class Pack(Base):
    __tablename__ = "packs"

    id: Mapped[int] = mapped_column(primary_key=True)
    uid: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"), index=True)
    status: Mapped[PackStatus] = mapped_column(
        Enum(PackStatus, native_enum=False, length=20), default=PackStatus.CREATED, index=True
    )
    print_count: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    batch: Mapped[Batch] = relationship(back_populates="packs")
    dispense: Mapped[Dispense | None] = relationship(back_populates="pack")
    events: Mapped[list[ScanEvent]] = relationship(back_populates="pack", order_by="ScanEvent.id")

    def ensure_can_transition_to(self, new_status: PackStatus) -> None:
        """Raise ``InvalidTransitionError`` if the lifecycle forbids ``new_status``."""
        if new_status not in ALLOWED_TRANSITIONS[self.status]:
            raise InvalidTransitionError(
                f"Pack {self.uid} is {self.status.value}; cannot become {new_status.value}."
            )

    def transition_to(self, new_status: PackStatus) -> None:
        self.ensure_can_transition_to(new_status)
        self.status = new_status


class Dispense(Base):
    __tablename__ = "dispenses"

    id: Mapped[int] = mapped_column(primary_key=True)
    # unique: a pack can only ever be dispensed once, even under concurrent scans
    pack_id: Mapped[int] = mapped_column(ForeignKey("packs.id"), unique=True)
    patient_ref: Mapped[str] = mapped_column(String(60), index=True)
    dispensed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    pack: Mapped[Pack] = relationship(back_populates="dispense")


class Recall(Base):
    __tablename__ = "recalls"

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"), unique=True)
    reason: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    batch: Mapped[Batch] = relationship(back_populates="recall")


class ScanEvent(Base):
    """Append-only audit log of everything that happens to a pack."""

    __tablename__ = "scan_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    pack_id: Mapped[int] = mapped_column(ForeignKey("packs.id"), index=True)
    event: Mapped[ScanEventType] = mapped_column(Enum(ScanEventType, native_enum=False, length=20))
    actor: Mapped[str] = mapped_column(String(80), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    pack: Mapped[Pack] = relationship(back_populates="events")
