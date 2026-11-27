"""REST API, version 1. Thin: validate input, call a service, shape the output."""

from fastapi import APIRouter, Depends, status

from medtrace.auth import require_staff
from medtrace.deps import RecallServiceDep, ScanServiceDep, SessionDep, SignerDep, StockServiceDep
from medtrace.domain.models import Pack
from medtrace.repositories import MedicineRepository
from medtrace.schemas import (
    ActorIn,
    BatchOut,
    DispenseIn,
    MedicineOut,
    PackOut,
    RecallImpactOut,
    RecallIn,
    ScanIn,
    StickerOut,
    StockEntryIn,
    StockEntryOut,
)
from medtrace.services.qr import QrSigner

router = APIRouter(prefix="/api/v1", tags=["v1"], dependencies=[Depends(require_staff)])


def _pack_out(pack: Pack, signer: QrSigner) -> PackOut:
    out = PackOut.model_validate(pack)
    out.qr_url = signer.url_for(pack.uid, pack.batch)
    return out


@router.get("/medicines", response_model=list[MedicineOut])
def list_medicines(session: SessionDep) -> list[MedicineOut]:
    return [MedicineOut.model_validate(m) for m in MedicineRepository(session).list_all()]


@router.post("/stock-entries", response_model=StockEntryOut, status_code=status.HTTP_201_CREATED)
def create_stock_entry(
    body: StockEntryIn, service: StockServiceDep, signer: SignerDep
) -> StockEntryOut:
    result = service.create_entry(body)
    return StockEntryOut(
        batch=BatchOut.model_validate(result.batch),
        packs=[_pack_out(p, signer) for p in result.packs],
    )


@router.post("/scans", response_model=PackOut)
def resolve_scan(body: ScanIn, service: ScanServiceDep, signer: SignerDep) -> PackOut:
    """Verify a scanned sticker and return the pack plus the fields decoded from it."""
    view = service.resolve(body.raw)
    out = _pack_out(view.pack, signer)
    if view.decoded is not None:
        out.decoded = StickerOut.model_validate(view.decoded, from_attributes=True)
    return out


@router.get("/packs/{uid}", response_model=PackOut)
def get_pack(uid: str, service: ScanServiceDep, signer: SignerDep) -> PackOut:
    return _pack_out(service.view(uid.upper()).pack, signer)


@router.post("/packs/{uid}/receive", response_model=PackOut)
def receive_pack(uid: str, body: ActorIn, service: ScanServiceDep, signer: SignerDep) -> PackOut:
    return _pack_out(service.receive(uid.upper(), body.actor), signer)


@router.post("/packs/{uid}/dispense", response_model=PackOut)
def dispense_pack(
    uid: str, body: DispenseIn, service: ScanServiceDep, signer: SignerDep
) -> PackOut:
    return _pack_out(service.dispense(uid.upper(), body.patient_ref, body.actor), signer)


@router.post("/recalls", response_model=RecallImpactOut, status_code=status.HTTP_201_CREATED)
def create_recall(body: RecallIn, service: RecallServiceDep) -> RecallImpactOut:
    recall = service.recall_batch(body)
    return service.impact(recall.id)


@router.get("/recalls/{recall_id}/impact", response_model=RecallImpactOut)
def recall_impact(recall_id: int, service: RecallServiceDep) -> RecallImpactOut:
    return service.impact(recall_id)
