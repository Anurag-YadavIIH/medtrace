"""Flat HTML form models, converted into the API schemas the services expect."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from medtrace.schemas import NewMedicineIn, StockEntryIn


class StockForm(BaseModel):
    """Mirrors the stock entry form. Empty strings mean 'not filled in'."""

    medicine_id: str = ""
    brand_name: str = ""
    generic_name: str = ""
    strength: str = ""
    form: str = ""
    manufacturer: str = ""
    batch_no: str = ""
    mfg_date: date
    expiry_date: date
    mrp: Decimal = Field(ge=0)
    units_per_pack: int
    pack_count: int
    actor: str = "clinic"

    def to_entry(self) -> StockEntryIn:
        """Raises ``pydantic.ValidationError`` with readable messages on bad input."""
        uses_existing = self.medicine_id.strip() != ""
        new_medicine = (
            None
            if uses_existing
            else NewMedicineIn(
                brand_name=self.brand_name.strip(),
                generic_name=self.generic_name.strip(),
                strength=self.strength.strip(),
                form=self.form.strip(),
                manufacturer=self.manufacturer.strip(),
            )
        )
        return StockEntryIn(
            medicine_id=int(self.medicine_id) if uses_existing else None,
            new_medicine=new_medicine,
            batch_no=self.batch_no,
            mfg_date=self.mfg_date,
            expiry_date=self.expiry_date,
            mrp=self.mrp,
            units_per_pack=self.units_per_pack,
            pack_count=self.pack_count,
            actor=self.actor or "clinic",
        )
