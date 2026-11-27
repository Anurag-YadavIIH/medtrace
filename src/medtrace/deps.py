"""FastAPI dependencies shared by the API and web routes."""

from collections.abc import Iterator
from datetime import date
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session, sessionmaker

from medtrace.services.druginfo import DrugInfoClient
from medtrace.services.medicines import MedicineService
from medtrace.services.qr import QrSigner
from medtrace.services.recalls import RecallService
from medtrace.services.scanning import Clock, ScanService
from medtrace.services.stock import StockService


def get_session(request: Request) -> Iterator[Session]:
    factory: sessionmaker[Session] = request.app.state.session_factory
    with factory() as session:
        yield session


def get_signer(request: Request) -> QrSigner:
    signer: QrSigner = request.app.state.signer
    return signer


def get_druginfo(request: Request) -> DrugInfoClient:
    client: DrugInfoClient = request.app.state.druginfo
    return client


def get_clock() -> Clock:
    """Overridden in tests to freeze 'today'."""
    return date.today


SessionDep = Annotated[Session, Depends(get_session)]
SignerDep = Annotated[QrSigner, Depends(get_signer)]
ClockDep = Annotated[Clock, Depends(get_clock)]
DrugInfoDep = Annotated[DrugInfoClient, Depends(get_druginfo)]


def get_stock_service(session: SessionDep) -> StockService:
    return StockService(session)


def get_scan_service(session: SessionDep, signer: SignerDep, clock: ClockDep) -> ScanService:
    return ScanService(session, signer, clock)


def get_recall_service(session: SessionDep) -> RecallService:
    return RecallService(session)


def get_medicine_service(session: SessionDep, druginfo: DrugInfoDep) -> MedicineService:
    return MedicineService(session, druginfo)


StockServiceDep = Annotated[StockService, Depends(get_stock_service)]
ScanServiceDep = Annotated[ScanService, Depends(get_scan_service)]
RecallServiceDep = Annotated[RecallService, Depends(get_recall_service)]
MedicineServiceDep = Annotated[MedicineService, Depends(get_medicine_service)]
