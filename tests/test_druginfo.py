import httpx
import pytest

from medtrace.domain.errors import NotFoundError, ValidationError
from medtrace.services.druginfo import MAX_CHARS, DrugInfoClient, parse_label, us_name
from tests.conftest import FDA_LABEL, make_druginfo


def test_indian_names_map_to_us_label_names() -> None:
    assert us_name("Paracetamol (Acetaminophen)") == "acetaminophen"
    assert us_name("Salbutamol") == "albuterol"
    assert us_name("Amoxicillin") == "amoxicillin"


def test_parse_label_strips_headings_and_links_to_dailymed() -> None:
    info = parse_label(FDA_LABEL, "acetaminophen")
    assert info.uses.startswith("temporarily relieves")
    assert info.side_effects.startswith("Stop use") or "pain gets worse" in info.side_effects
    assert info.warnings.startswith("Liver warning")
    assert info.source_url.endswith("setid=abc-123")


def test_long_sections_are_shortened_at_a_sentence() -> None:
    long = {"purpose": ["Uses. " + "This is one sentence. " * 80]}
    info = parse_label(long, "x")
    assert len(info.uses) <= MAX_CHARS + 2 and info.uses.endswith("…")


def test_fetch_success_and_errors() -> None:
    client = make_druginfo()
    assert "minor aches" in client.fetch("Paracetamol").uses
    with pytest.raises(NotFoundError):
        client.fetch("Amoxicillin")
    with pytest.raises(ValidationError, match="plain generic name"):
        client.fetch('x" OR 1')
    with pytest.raises(ValidationError, match="turned off"):
        DrugInfoClient(enabled=False).fetch("paracetamol")


def test_fetch_handles_network_and_server_failures() -> None:
    def boom(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    with pytest.raises(ValidationError, match="Could not reach"):
        DrugInfoClient(httpx.Client(transport=httpx.MockTransport(boom))).fetch("paracetamol")

    def server_error(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    with pytest.raises(ValidationError, match="did not answer"):
        DrugInfoClient(httpx.Client(transport=httpx.MockTransport(server_error))).fetch("x")

    def empty(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"results": []})

    with pytest.raises(NotFoundError):
        DrugInfoClient(httpx.Client(transport=httpx.MockTransport(empty))).fetch("x")
