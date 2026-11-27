"""Business rules, tested through the service layer without HTTP."""

from datetime import date

import pytest
from pydantic import ValidationError as PydanticValidationError

from medtrace.domain.errors import (
    ConflictError,
    ExpiredError,
    InvalidTransitionError,
    NotFoundError,
    RecalledError,
    SignatureError,
)
from medtrace.domain.models import PackStatus, ScanEventType
from medtrace.schemas import DispenseIn, RecallIn
from medtrace.services.recalls import RecallService
from medtrace.services.scanning import AlertLevel, ScanService
from medtrace.services.stock import StockService
from tests.conftest import SIGNER, make_entry, tamper

# ---------- Stock entry ----------


def test_stock_entry_creates_one_pack_per_physical_pack(stock: StockService) -> None:
    result = stock.create_entry(make_entry(pack_count=7))
    assert result.batch.batch_no == "5JAA"  # normalised to upper case
    assert result.batch.mrp_paise == 11550
    assert len(result.packs) == 7
    assert len({p.uid for p in result.packs}) == 7
    assert all(p.status is PackStatus.CREATED for p in result.packs)
    assert all(p.events[0].event is ScanEventType.CREATED for p in result.packs)


def test_same_batch_again_adds_packs_to_it(stock: StockService) -> None:
    first = stock.create_entry(make_entry(pack_count=2))
    second = stock.create_entry(make_entry(pack_count=3))
    assert first.batch.id == second.batch.id
    assert len(second.batch.packs) == 5


def test_same_batch_with_different_mrp_is_refused(stock: StockService) -> None:
    stock.create_entry(make_entry())
    with pytest.raises(ConflictError, match="different dates or MRP"):
        stock.create_entry(make_entry(mrp="120.00"))


def test_existing_medicine_can_be_chosen_by_id(stock: StockService) -> None:
    result = stock.create_entry(make_entry(new_medicine=None, medicine_id=1, batch_no="P1"))
    assert result.batch.medicine.brand_name == "Paracetamol"


def test_unknown_medicine_id(stock: StockService) -> None:
    with pytest.raises(NotFoundError):
        stock.create_entry(make_entry(new_medicine=None, medicine_id=999))


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"expiry_date": date(2025, 1, 1)}, "Expiry date must be after"),
        ({"batch_no": "5J AA!"}, "Batch no. may contain"),
        ({"medicine_id": 1}, "either medicine_id or new_medicine"),
        ({"pack_count": 0}, "greater than 0"),
    ],
)
def test_bad_stock_entries_are_rejected(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(PydanticValidationError, match=message):
        make_entry(**overrides)


def test_reprint_keeps_the_same_uid(stock: StockService) -> None:
    pack = stock.create_entry(make_entry(pack_count=1)).packs[0]
    reprinted = stock.record_reprint(pack.uid, "clinic")
    assert reprinted.uid == pack.uid
    assert reprinted.print_count == 2


# ---------- Scanning ----------


def _sticker_url(scans: ScanService, uid: str) -> str:
    batch = scans.view(uid).pack.batch
    return SIGNER.url_for(uid, batch)


def test_scan_resolves_a_genuine_sticker(stock: StockService, scans: ScanService) -> None:
    uid = stock.create_entry(make_entry(pack_count=1)).packs[0].uid
    view = scans.resolve(_sticker_url(scans, uid))
    assert view.pack.uid == uid
    assert view.decoded is not None and view.decoded.batch_no == "5JAA"
    assert scans.resolve(uid).decoded is None  # typed by hand: nothing to decode
    assert view.can_receive and not view.can_dispense
    assert view.alerts[0].level is AlertLevel.OK


def test_scan_rejects_a_tampered_sticker(stock: StockService, scans: ScanService) -> None:
    uid = stock.create_entry(make_entry(pack_count=1)).packs[0].uid
    with pytest.raises(SignatureError):
        scans.resolve(tamper(_sticker_url(scans, uid), batch_no="9ZZZ"))


def test_full_lifecycle_receive_then_dispense(stock: StockService, scans: ScanService) -> None:
    uid = stock.create_entry(make_entry(pack_count=1)).packs[0].uid
    scans.receive(uid, "pharmacist")
    pack = scans.dispense(uid, "OPD-42", "pharmacist")
    assert pack.status is PackStatus.DISPENSED
    assert pack.dispense is not None and pack.dispense.patient_ref == "OPD-42"
    assert [e.event for e in pack.events] == [
        ScanEventType.CREATED,
        ScanEventType.RECEIVED,
        ScanEventType.DISPENSED,
    ]


def test_cannot_dispense_before_receiving(stock: StockService, scans: ScanService) -> None:
    uid = stock.create_entry(make_entry(pack_count=1)).packs[0].uid
    with pytest.raises(InvalidTransitionError):
        scans.dispense(uid, "OPD-1", "pharmacist")
    assert scans.view(uid).pack.events[-1].event is ScanEventType.BLOCKED


def test_cannot_dispense_twice(stock: StockService, scans: ScanService) -> None:
    uid = stock.create_entry(make_entry(pack_count=1)).packs[0].uid
    scans.receive(uid, "p")
    scans.dispense(uid, "OPD-1", "p")
    with pytest.raises(InvalidTransitionError):
        scans.dispense(uid, "OPD-2", "p")
    assert scans.view(uid).alerts[0].message.startswith("Already dispensed")


def test_cannot_dispense_expired_stock(stock: StockService, session) -> None:  # type: ignore[no-untyped-def]
    uid = stock.create_entry(make_entry(pack_count=1)).packs[0].uid
    later = ScanService(session, SIGNER, clock=lambda: date(2028, 1, 1))
    later.receive(uid, "p")
    with pytest.raises(ExpiredError):
        later.dispense(uid, "OPD-1", "p")
    assert later.view(uid).alerts[0].level is AlertLevel.DANGER


def test_near_expiry_warning(stock: StockService, session) -> None:  # type: ignore[no-untyped-def]
    uid = stock.create_entry(make_entry(pack_count=1)).packs[0].uid
    soon = ScanService(session, SIGNER, clock=lambda: date(2027, 11, 15))
    assert soon.view(uid).alerts[0].level is AlertLevel.WARNING


def test_patient_ref_must_not_be_a_name() -> None:
    with pytest.raises(PydanticValidationError, match="not a name"):
        DispenseIn(patient_ref="Ramesh Kumar")


# ---------- Recalls ----------


def test_recall_quarantines_stock_and_lists_patients(
    stock: StockService, scans: ScanService, recalls: RecallService
) -> None:
    result = stock.create_entry(make_entry(pack_count=3))
    a, b, _c = (p.uid for p in result.packs)
    scans.receive(a, "p")
    scans.dispense(a, "OPD-7", "p")
    scans.receive(b, "p")

    recall = recalls.recall_batch(
        RecallIn(batch_id=result.batch.id, reason="NSQ: assay failure", source="CDSCO NSQ Oct 2026")
    )
    impact = recalls.impact(recall.id)

    assert [i.patient_ref for i in impact.dispensed] == ["OPD-7"]
    assert len(impact.quarantined) == 2
    assert impact.batch.is_recalled
    assert scans.view(a).alerts[0].message.startswith("RECALLED")


def test_recalled_stock_cannot_be_received_dispensed_or_restocked(
    stock: StockService, scans: ScanService, recalls: RecallService
) -> None:
    result = stock.create_entry(make_entry(pack_count=1))
    uid = result.packs[0].uid
    recalls.recall_batch(RecallIn(batch_id=result.batch.id, reason="NSQ", source="CDSCO"))

    with pytest.raises(RecalledError):
        scans.receive(uid, "p")
    with pytest.raises(RecalledError):
        scans.dispense(uid, "OPD-1", "p")
    with pytest.raises(ConflictError, match="recalled"):
        stock.create_entry(make_entry(pack_count=1))
    with pytest.raises(ConflictError, match="already recalled"):
        recalls.recall_batch(RecallIn(batch_id=result.batch.id, reason="NSQ", source="CDSCO"))


def test_recall_unknown_ids(recalls: RecallService) -> None:
    with pytest.raises(NotFoundError):
        recalls.recall_batch(RecallIn(batch_id=999, reason="NSQ", source="CDSCO"))
    with pytest.raises(NotFoundError):
        recalls.impact(999)
