"""Demo data so a fresh server is ready to show straight away.

Demo packs use fixed IDs (DEM0000001 ...). Free hosting can wipe the database when the
server sleeps; with fixed IDs and a fixed signing key, demo stickers printed once keep
working after every restart. Real stock always gets random IDs.

The medicine text is SAMPLE content. Replace it from the Medicines page with the official
label, reviewed by a pharmacist, before real use.
"""

from datetime import date

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from medtrace.db import transaction
from medtrace.domain.models import Batch, Medicine, Pack, ScanEvent, ScanEventType

_SAMPLE_SOURCE = "Sample text for the demo. Not yet reviewed by a pharmacist."

DEMO_MEDICINES: tuple[dict[str, str], ...] = (
    {
        "brand_name": "Paracetamol",
        "generic_name": "Paracetamol",
        "strength": "500 mg",
        "form": "Tablet",
        "manufacturer": "Demo Pharma Ltd",
        "uses": "Fever and mild to moderate pain such as headache, toothache and body ache.",
        "dosage": "Take exactly as prescribed by your doctor. Do not exceed the stated dose.",
        "side_effects": "Usually well tolerated. Rarely: skin rash or allergic reaction.",
        "warnings": "Taking more than the prescribed dose can cause serious liver damage. "
        "Avoid alcohol. Check other medicines for paracetamol to avoid a double dose.",
    },
    {
        "brand_name": "Amoxicillin",
        "generic_name": "Amoxicillin",
        "strength": "500 mg",
        "form": "Capsule",
        "manufacturer": "Demo Pharma Ltd",
        "uses": "Bacterial infections of the ear, throat, chest, urinary tract and skin.",
        "dosage": "Take as prescribed by your doctor and finish the full course.",
        "side_effects": "Diarrhoea, nausea, skin rash.",
        "warnings": "Do not take if you are allergic to penicillin. Seek help at once for "
        "swelling of the face, breathing difficulty or a severe rash.",
    },
)

# (medicine index, batch no., mfg, expiry, MRP in paise, units per pack, number of packs)
DEMO_BATCHES = (
    (0, "PCM-DEMO-01", date(2026, 1, 1), date(2028, 12, 31), 2500, 10, 6),
    (1, "AMX-DEMO-02", date(2026, 3, 1), date(2028, 2, 29), 11550, 10, 4),
)


def demo_uid(n: int) -> str:
    return f"DEM{n:07d}"


def seed_demo_data(session: Session) -> None:
    """Insert demo medicines and stock into an empty database. Does nothing otherwise.

    If another server instance seeds at the same moment, the unique pack IDs make one of
    the two inserts fail; that one simply leaves the other's data in place.
    """
    try:
        _insert_demo(session)
    except IntegrityError:
        session.rollback()


def _insert_demo(session: Session) -> None:
    with transaction(session):
        if session.scalar(select(Medicine.id).limit(1)) is not None:
            return
        medicines = [Medicine(info_source=_SAMPLE_SOURCE, **m) for m in DEMO_MEDICINES]
        session.add_all(medicines)
        n = 0
        for med_i, batch_no, mfg, exp, mrp, units, count in DEMO_BATCHES:
            batch = Batch(
                medicine=medicines[med_i],
                batch_no=batch_no,
                mfg_date=mfg,
                expiry_date=exp,
                mrp_paise=mrp,
                units_per_pack=units,
            )
            session.add(batch)
            for _ in range(count):
                n += 1
                pack = Pack(uid=demo_uid(n), batch=batch)
                session.add(pack)
                session.add(ScanEvent(pack=pack, event=ScanEventType.CREATED, actor="demo"))
