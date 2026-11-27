"""Pydantic schemas: validated input and serialised output for the API and forms."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from medtrace.domain.models import PackStatus

MAX_PACKS_PER_ENTRY = 500
_BATCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-/]*$")
_PATIENT_REF_RE = re.compile(r"^[A-Za-z0-9\-/]+$")


class NewMedicineIn(BaseModel):
    brand_name: str = Field(min_length=1, max_length=120)
    generic_name: str = Field(min_length=1, max_length=160)
    strength: str = Field(min_length=1, max_length=60)
    form: str = Field(min_length=1, max_length=40)
    manufacturer: str = Field(min_length=1, max_length=160)


class StockEntryIn(BaseModel):
    """One stock receipt typed in at the clinic. Either ``medicine_id`` or ``new_medicine``."""

    medicine_id: int | None = None
    new_medicine: NewMedicineIn | None = None
    batch_no: str = Field(min_length=1, max_length=40)
    mfg_date: date
    expiry_date: date
    mrp: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    units_per_pack: int = Field(gt=0, le=10_000)
    pack_count: int = Field(gt=0, le=MAX_PACKS_PER_ENTRY)
    actor: str = Field(default="clinic", max_length=80)

    @field_validator("batch_no")
    @classmethod
    def _normalise_batch(cls, value: str) -> str:
        value = value.strip().upper()
        if not _BATCH_RE.match(value):
            raise ValueError("Batch no. may contain only letters, digits, '-' and '/'.")
        return value

    @model_validator(mode="after")
    def _check_consistency(self) -> StockEntryIn:
        if (self.medicine_id is None) == (self.new_medicine is None):
            raise ValueError("Give either medicine_id or new_medicine, not both.")
        if self.expiry_date <= self.mfg_date:
            raise ValueError("Expiry date must be after manufacturing date.")
        return self

    @property
    def mrp_paise(self) -> int:
        return int(self.mrp * 100)

    def require_new_medicine(self) -> NewMedicineIn:
        if self.new_medicine is None:  # pragma: no cover - prevented by _check_consistency
            raise ValueError("new_medicine is required when medicine_id is not given.")
        return self.new_medicine


class DispenseIn(BaseModel):
    patient_ref: str = Field(min_length=1, max_length=60, description="OPD or prescription no.")
    actor: str = Field(default="pharmacist", max_length=80)

    @field_validator("patient_ref")
    @classmethod
    def _check_ref(cls, value: str) -> str:
        value = value.strip().upper()
        if not _PATIENT_REF_RE.match(value):
            raise ValueError("Use the OPD or prescription number, not a name.")
        return value


class MedicineInfoIn(BaseModel):
    """Patient-facing text for a medicine, saved only after a pharmacist reviews it."""

    uses: str = Field(default="", max_length=4000)
    dosage: str = Field(default="", max_length=4000)
    side_effects: str = Field(default="", max_length=4000)
    warnings: str = Field(default="", max_length=4000)
    info_source: str = Field(min_length=3, max_length=255)
    info_source_url: str = Field(default="", max_length=500)
    reviewed_by: str = Field(min_length=2, max_length=80)

    @field_validator("info_source_url")
    @classmethod
    def _https_only(cls, value: str) -> str:
        value = value.strip()
        if value and not value.startswith("https://"):
            raise ValueError("Source link must start with https://")
        return value


class ActorIn(BaseModel):
    actor: str = Field(default="pharmacist", max_length=80)


class ScanIn(BaseModel):
    raw: str = Field(min_length=1, max_length=500, description="Decoded QR text or a UID")


class RecallIn(BaseModel):
    batch_id: int
    reason: str = Field(min_length=3, max_length=2000)
    source: str = Field(min_length=3, max_length=255)
    actor: str = Field(default="admin", max_length=80)


# ---------- Output ----------


class MedicineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    brand_name: str
    generic_name: str
    strength: str
    form: str
    manufacturer: str


class BatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    batch_no: str
    mfg_date: date
    expiry_date: date
    mrp_rupees: str
    units_per_pack: int
    is_recalled: bool
    medicine: MedicineOut


class StickerOut(BaseModel):
    """Billing fields decoded from a signed sticker."""

    batch_no: str
    mfg: str
    exp: str
    mrp_paise: int
    units: int


class PackOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uid: str
    status: PackStatus
    print_count: int
    batch: BatchOut
    qr_url: str = ""
    decoded: StickerOut | None = None


class StockEntryOut(BaseModel):
    batch: BatchOut
    packs: list[PackOut]


class ImpactItem(BaseModel):
    uid: str
    status: PackStatus
    patient_ref: str | None = None
    dispensed_at: datetime | None = None


class RecallImpactOut(BaseModel):
    recall_id: int
    batch: BatchOut
    reason: str
    source: str
    quarantined: list[ImpactItem]
    dispensed: list[ImpactItem]
