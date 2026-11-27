"""Shared fixtures: an in-memory database, services with a frozen clock, and an HTTP client."""

import dataclasses
from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from medtrace.config import Settings
from medtrace.db import Base, build_session_factory
from medtrace.deps import get_clock
from medtrace.main import create_app
from medtrace.schemas import NewMedicineIn, StockEntryIn
from medtrace.seed import seed_demo_data
from medtrace.services.druginfo import DrugInfoClient
from medtrace.services.qr import QrSigner, StickerData, parse_scan
from medtrace.services.recalls import RecallService
from medtrace.services.scanning import ScanService
from medtrace.services.stock import StockService

TODAY = date(2026, 11, 27)
PIN = "4321"
SIGNER = QrSigner(base_url="https://medtrace.test", key=b"test-key", sig_length=10)


def tamper(url: str, **changes: object) -> str:
    """Re-encode a sticker's payload with some fields changed, keeping the old signature."""
    code = parse_scan(url)
    assert code.payload is not None
    changed = dataclasses.replace(StickerData.decode(code.payload), **changes)  # type: ignore[arg-type]
    return url.replace(code.payload, changed.encode())


FDA_LABEL = {
    "set_id": "abc-123",
    "indications_and_usage": ["Uses temporarily relieves minor aches and pains due to: headache"],
    "dosage_and_administration": ["Directions do not take more than directed"],
    "warnings": ["Warnings Liver warning: this product contains acetaminophen."],
    "stop_use": ["Stop use and ask a doctor if pain gets worse"],
}


def fake_openfda(request: httpx.Request) -> httpx.Response:
    search = request.url.params.get("search", "")
    if '"acetaminophen"' in search:
        return httpx.Response(200, json={"results": [FDA_LABEL]})
    return httpx.Response(404, json={"error": {"code": "NOT_FOUND"}})


def make_druginfo() -> DrugInfoClient:
    return DrugInfoClient(httpx.Client(transport=httpx.MockTransport(fake_openfda)))


@pytest.fixture
def session() -> Iterator[Session]:
    from sqlalchemy import create_engine

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with build_session_factory(engine)() as s:
        seed_demo_data(s)
        yield s
    engine.dispose()


@pytest.fixture
def stock(session: Session) -> StockService:
    return StockService(session)


@pytest.fixture
def scans(session: Session) -> ScanService:
    return ScanService(session, SIGNER, clock=lambda: TODAY)


@pytest.fixture
def recalls(session: Session) -> RecallService:
    return RecallService(session)


def make_entry(**overrides: object) -> StockEntryIn:
    data: dict[str, object] = {
        "new_medicine": NewMedicineIn(
            brand_name="Sensodyne",
            generic_name="Potassium nitrate",
            strength="30 ml",
            form="Solution",
            manufacturer="Example Ltd",
        ),
        "batch_no": "5jaa",
        "mfg_date": date(2026, 1, 1),
        "expiry_date": date(2027, 12, 31),
        "mrp": Decimal("115.50"),
        "units_per_pack": 1,
        "pack_count": 7,
    }
    data.update(overrides)
    return StockEntryIn.model_validate(data)


def _app(tmp_path):  # type: ignore[no-untyped-def]
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        public_base_url="https://medtrace.test",
        signing_key="test-key",  # type: ignore[arg-type]
        staff_pin=PIN,  # type: ignore[arg-type]
    )
    app = create_app(settings, druginfo=make_druginfo())
    app.dependency_overrides[get_clock] = lambda: lambda: TODAY
    return app


@pytest.fixture
def anon(tmp_path) -> Iterator[TestClient]:  # type: ignore[no-untyped-def]
    """A visitor who is not signed in: a patient."""
    with TestClient(_app(tmp_path), base_url="https://testserver") as c:
        yield c


@pytest.fixture
def client(tmp_path) -> Iterator[TestClient]:  # type: ignore[no-untyped-def]
    """A signed-in staff member."""
    with TestClient(_app(tmp_path), base_url="https://testserver") as c:
        assert c.post("/login", data={"pin": PIN}, follow_redirects=False).status_code == 303
        yield c
