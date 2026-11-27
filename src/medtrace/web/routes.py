"""HTML pages. Same services as the API, so both follow identical rules.

``public`` holds what patients and visitors may open; ``staff`` needs a signed-in PIN.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Query, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError as PydanticValidationError

from medtrace.auth import is_staff, pin_matches, require_staff, safe_next, sign_in, sign_out
from medtrace.deps import (
    ClockDep,
    MedicineServiceDep,
    RecallServiceDep,
    ScanServiceDep,
    SessionDep,
    SignerDep,
    StockServiceDep,
)
from medtrace.domain.errors import DomainError, SignatureError
from medtrace.domain.models import Pack
from medtrace.repositories import BatchRepository, MedicineRepository, PackRepository
from medtrace.schemas import DispenseIn, MedicineInfoIn, RecallIn
from medtrace.services.qr import QrSigner, parse_scan, render_svg
from medtrace.services.scanning import assess
from medtrace.web.forms import StockForm

TEMPLATES = Jinja2Templates(directory=Path(__file__).parent / "templates")
TEMPLATES.env.globals["is_staff"] = is_staff
public = APIRouter(include_in_schema=False)
staff = APIRouter(include_in_schema=False, dependencies=[Depends(require_staff)])


def _page(request: Request, name: str, status_code: int = 200, **context: Any) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(request, name, context, status_code=status_code)


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER)


def _label(pack: Pack, signer: QrSigner) -> dict[str, Any]:
    url = signer.url_for(pack.uid, pack.batch)
    return {"pack": pack, "url": url, "svg": render_svg(url)}


def _form_errors(exc: PydanticValidationError) -> list[str]:
    return [err["msg"].removeprefix("Value error, ") for err in exc.errors()]


# ---------- Sign in ----------


@public.get("/login", response_class=HTMLResponse)
def login_page(
    request: Request, next_path: Annotated[str, Query(alias="next")] = "/"
) -> HTMLResponse:
    return _page(request, "login.html", next=safe_next(next_path), error="")


@public.post("/login", response_model=None)
def login(
    request: Request,
    pin: Annotated[str, Form(max_length=40)],
    next_path: Annotated[str, Form(alias="next")] = "/",
) -> Response:
    if not pin_matches(request, pin):
        return _page(
            request,
            "login.html",
            status_code=status.HTTP_401_UNAUTHORIZED,
            next=safe_next(next_path),
            error="Wrong PIN. Try again.",
        )
    sign_in(request)
    return _redirect(safe_next(next_path))


@public.post("/logout")
def logout(request: Request) -> Response:
    sign_out(request)
    return _redirect("/login")


# ---------- Dashboard ----------


@staff.get("/", response_class=HTMLResponse)
def dashboard(request: Request, session: SessionDep) -> HTMLResponse:
    batches = BatchRepository(session).list_recent(limit=20)
    return _page(request, "dashboard.html", batches=batches)


# ---------- Clinic: stock entry and stickers ----------


@staff.get("/stock/new", response_class=HTMLResponse)
def stock_form(request: Request, session: SessionDep) -> HTMLResponse:
    medicines = MedicineRepository(session).list_all()
    return _page(request, "stock_form.html", medicines=medicines, values={}, errors=[])


@staff.post("/stock/review", response_class=HTMLResponse)
def stock_review(
    request: Request,
    form: Annotated[StockForm, Form()],
    session: SessionDep,
    service: StockServiceDep,
) -> HTMLResponse:
    try:
        entry = form.to_entry()
        medicine = service.preview_medicine(entry)
    except PydanticValidationError as exc:
        medicines = MedicineRepository(session).list_all()
        return _page(
            request,
            "stock_form.html",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            medicines=medicines,
            values=form.model_dump(mode="json"),
            errors=_form_errors(exc),
        )
    return _page(
        request, "stock_review.html", entry=entry, medicine=medicine, form=form.model_dump()
    )


@staff.post("/stock")
def stock_create(form: Annotated[StockForm, Form()], service: StockServiceDep) -> Response:
    result = service.create_entry(form.to_entry())
    return _redirect(f"/batches/{result.batch.id}/labels")


@staff.get("/batches/{batch_id}/labels", response_class=HTMLResponse)
def batch_labels(
    request: Request, batch_id: int, session: SessionDep, signer: SignerDep
) -> HTMLResponse:
    batch = BatchRepository(session).get(batch_id)
    packs = PackRepository(session).for_batch(batch_id)
    labels = [_label(p, signer) for p in packs]
    return _page(request, "labels.html", batch=batch, labels=labels)


@staff.post("/packs/{uid}/reprint", response_class=HTMLResponse)
def reprint_label(
    request: Request,
    uid: str,
    service: StockServiceDep,
    signer: SignerDep,
    actor: Annotated[str, Form()] = "clinic",
) -> HTMLResponse:
    pack = service.record_reprint(uid.upper(), actor)
    return _page(request, "labels.html", batch=pack.batch, labels=[_label(pack, signer)])


# ---------- Medicine information for patients ----------


@staff.get("/medicines", response_class=HTMLResponse)
def medicines_page(request: Request, service: MedicineServiceDep) -> HTMLResponse:
    return _page(request, "medicines.html", medicines=service.list_all())


@staff.get("/medicines/{medicine_id}", response_class=HTMLResponse)
def medicine_edit(request: Request, medicine_id: int, service: MedicineServiceDep) -> HTMLResponse:
    medicine = service.get(medicine_id)
    values = {
        "uses": medicine.uses,
        "dosage": medicine.dosage,
        "side_effects": medicine.side_effects,
        "warnings": medicine.warnings,
        "info_source": medicine.info_source,
        "info_source_url": medicine.info_source_url,
    }
    return _page(
        request, "medicine_edit.html", medicine=medicine, values=values, errors=[], notice=""
    )


@staff.post("/medicines/{medicine_id}/lookup", response_class=HTMLResponse)
def medicine_lookup(
    request: Request, medicine_id: int, service: MedicineServiceDep
) -> HTMLResponse:
    medicine = service.get(medicine_id)
    try:
        values = service.lookup_official(medicine_id)
    except DomainError as exc:
        return _page(
            request,
            "medicine_edit.html",
            status_code=status.HTTP_502_BAD_GATEWAY,
            medicine=medicine,
            values={},
            errors=[exc.message],
            notice="",
        )
    return _page(
        request,
        "medicine_edit.html",
        medicine=medicine,
        values=values,
        errors=[],
        notice="Filled in from the official label. Read it, shorten or correct it, then save.",
    )


@staff.post("/medicines/{medicine_id}", response_model=None)
def medicine_save(
    medicine_id: int,
    form: Annotated[MedicineInfoIn, Form()],
    service: MedicineServiceDep,
) -> Response:
    service.save_info(medicine_id, form)
    return _redirect("/medicines")


# ---------- Pharmacist: scan, receive, dispense ----------


@staff.get("/scan", response_class=HTMLResponse)
def scan_page(request: Request) -> HTMLResponse:
    return _page(request, "scan.html")


@staff.get("/scan/resolve", response_class=HTMLResponse)
def scan_resolve(
    request: Request, service: ScanServiceDep, raw: Annotated[str, Query(max_length=500)]
) -> HTMLResponse:
    return _page(request, "pack.html", view=service.resolve(raw))


@staff.get("/packs/{uid}", response_class=HTMLResponse)
def pack_page(request: Request, uid: str, service: ScanServiceDep) -> HTMLResponse:
    return _page(request, "pack.html", view=service.view(uid.upper()))


@staff.post("/packs/{uid}/receive")
def pack_receive(
    uid: str, service: ScanServiceDep, actor: Annotated[str, Form()] = "pharmacist"
) -> Response:
    service.receive(uid.upper(), actor)
    return _redirect(f"/packs/{uid.upper()}")


@staff.post("/packs/{uid}/dispense")
def pack_dispense(
    uid: str,
    service: ScanServiceDep,
    patient_ref: Annotated[str, Form()],
    actor: Annotated[str, Form()] = "pharmacist",
) -> Response:
    body = DispenseIn(patient_ref=patient_ref, actor=actor)
    service.dispense(uid.upper(), body.patient_ref, body.actor)
    return _redirect(f"/packs/{uid.upper()}")


# ---------- Admin: recalls ----------


@staff.get("/recalls", response_class=HTMLResponse)
def recalls_page(request: Request, session: SessionDep, service: RecallServiceDep) -> HTMLResponse:
    batches = [b for b in BatchRepository(session).list_recent(limit=200) if not b.is_recalled]
    return _page(request, "recalls.html", batches=batches, recalls=service.list_recalls())


@staff.post("/recalls")
def recall_create(
    service: RecallServiceDep,
    batch_id: Annotated[int, Form()],
    reason: Annotated[str, Form()],
    source: Annotated[str, Form()],
    actor: Annotated[str, Form()] = "admin",
) -> Response:
    recall = service.recall_batch(
        RecallIn(batch_id=batch_id, reason=reason, source=source, actor=actor)
    )
    return _redirect(f"/recalls/{recall.id}")


@staff.get("/recalls/{recall_id}", response_class=HTMLResponse)
def recall_detail(request: Request, recall_id: int, service: RecallServiceDep) -> HTMLResponse:
    return _page(request, "recall_detail.html", impact=service.impact(recall_id))


# ---------- The sticker URL: patient page, or pharmacist screen for signed-in staff ----------


@public.get("/p/{uid}", response_class=HTMLResponse)
def sticker_page(
    request: Request,
    uid: str,
    session: SessionDep,
    signer: SignerDep,
    clock: ClockDep,
    scans: ScanServiceDep,
) -> HTMLResponse:
    if is_staff(request):
        # A signed-in pharmacist scanned with the phone camera: verify and decode.
        return _page(request, "pack.html", view=scans.resolve(str(request.url)))

    pack = PackRepository(session).get_by_uid(uid.upper())
    try:
        code = parse_scan(str(request.url))
        signer.verify(code, pack.batch)
        verified = code.is_signed
    except SignatureError:
        verified = False
    return _page(
        request,
        "patient.html",
        pack=pack,
        medicine=pack.batch.medicine,
        alerts=assess(pack, clock(), for_patient=True),
        verified=verified,
    )
