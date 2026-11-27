"""Patient-facing medicine information: look up the official label, review, save."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from medtrace.db import transaction
from medtrace.domain.models import Medicine
from medtrace.repositories import MedicineRepository
from medtrace.schemas import MedicineInfoIn
from medtrace.services.druginfo import DrugInfoClient


class MedicineService:
    def __init__(self, session: Session, druginfo: DrugInfoClient) -> None:
        self._session = session
        self._medicines = MedicineRepository(session)
        self._druginfo = druginfo

    def list_all(self) -> Sequence[Medicine]:
        return self._medicines.list_all()

    def get(self, medicine_id: int) -> Medicine:
        return self._medicines.get(medicine_id)

    def lookup_official(self, medicine_id: int) -> dict[str, str]:
        """Pre-fill values from the official label. Nothing is saved until review."""
        medicine = self._medicines.get(medicine_id)
        label = self._druginfo.fetch(medicine.generic_name)
        return {
            "uses": label.uses,
            "dosage": label.dosage,
            "side_effects": label.side_effects,
            "warnings": label.warnings,
            "info_source": label.source,
            "info_source_url": label.source_url,
        }

    def save_info(self, medicine_id: int, info: MedicineInfoIn) -> Medicine:
        with transaction(self._session):
            medicine = self._medicines.get(medicine_id)
            medicine.uses = info.uses.strip()
            medicine.dosage = info.dosage.strip()
            medicine.side_effects = info.side_effects.strip()
            medicine.warnings = info.warnings.strip()
            medicine.info_source = info.info_source.strip()
            medicine.info_source_url = info.info_source_url
            medicine.info_reviewed_by = info.reviewed_by.strip()
            medicine.info_reviewed_at = datetime.now(UTC)
        return medicine
