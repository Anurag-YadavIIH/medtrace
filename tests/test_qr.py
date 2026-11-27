from datetime import date

import pytest

from medtrace.domain.errors import SignatureError
from medtrace.domain.models import Batch
from medtrace.services.qr import (
    UID_LENGTH,
    StickerData,
    decode_verified,
    is_valid_uid,
    new_pack_uid,
    parse_scan,
    qr_version,
    render_svg,
)
from tests.conftest import SIGNER, tamper

BATCH = Batch(
    batch_no="5JAA",
    mfg_date=date(2026, 1, 1),
    expiry_date=date(2027, 12, 31),
    mrp_paise=11550,
    units_per_pack=1,
)


def test_uids_are_valid_and_distinct() -> None:
    uids = {new_pack_uid() for _ in range(1000)}
    assert len(uids) == 1000
    assert all(len(u) == UID_LENGTH and is_valid_uid(u) for u in uids)


def test_payload_round_trip_carries_every_billing_field() -> None:
    data = StickerData.from_batch(BATCH)
    assert StickerData.decode(data.encode()) == data
    assert (data.mfg, data.exp, data.mrp_rupees, data.exp_display) == (
        "2601",
        "2712",
        "115.50",
        "12/2027",
    )


def test_signed_url_decodes_offline_and_verifies_against_records() -> None:
    url = SIGNER.url_for("7K2M9XQ4TB", BATCH)
    code = parse_scan(url)
    assert code.uid == "7K2M9XQ4TB" and code.is_signed
    assert decode_verified(code, SIGNER.key).batch_no == "5JAA"
    assert SIGNER.verify(code, BATCH) == StickerData.from_batch(BATCH)


def test_qr_stays_small_enough_for_a_25mm_sticker() -> None:
    url = SIGNER.url_for("7K2M9XQ4TB", BATCH).replace(
        "https://medtrace.test", "https://medtrace-demo-x1y2.onrender.com"
    )
    assert qr_version(url) <= 6  # 41 x 41 modules: about 0.5 mm each at 22 mm


@pytest.mark.parametrize(
    "changes", [{"batch_no": "5JBB"}, {"exp": "2912"}, {"mrp_paise": 1}, {"units": 99}]
)
def test_any_changed_field_breaks_the_signature(changes: dict[str, object]) -> None:
    url = tamper(SIGNER.url_for("7K2M9XQ4TB", BATCH), **changes)
    with pytest.raises(SignatureError):
        SIGNER.verify(parse_scan(url), BATCH)


def test_forged_signature_is_rejected() -> None:
    url = SIGNER.url_for("7K2M9XQ4TB", BATCH)
    with pytest.raises(SignatureError):
        SIGNER.verify(parse_scan(url[:-3] + "AAA"), BATCH)


def test_genuine_sticker_for_a_different_batch_is_rejected() -> None:
    other = Batch(
        batch_no="ZZ9",
        mfg_date=BATCH.mfg_date,
        expiry_date=BATCH.expiry_date,
        mrp_paise=BATCH.mrp_paise,
        units_per_pack=1,
    )
    with pytest.raises(SignatureError, match="do not match"):
        SIGNER.verify(parse_scan(SIGNER.url_for("7K2M9XQ4TB", other)), BATCH)


def test_damaged_payload_is_rejected() -> None:
    with pytest.raises(SignatureError, match="damaged"):
        StickerData.decode("!!!not-base64")
    with pytest.raises(SignatureError, match="no sticker data"):
        decode_verified(parse_scan("7K2M9XQ4TB"), SIGNER.key)


def test_bare_uid_is_accepted_case_insensitively() -> None:
    code = parse_scan("  7k2m9xq4tb ")
    assert code.uid == "7K2M9XQ4TB"
    assert not code.is_signed
    assert SIGNER.verify(code, BATCH) is None


@pytest.mark.parametrize("raw", ["hello", "https://example.com/other/path", "https://x/p/SHORT"])
def test_foreign_codes_are_rejected(raw: str) -> None:
    with pytest.raises(SignatureError):
        parse_scan(raw)


def test_render_svg_produces_svg() -> None:
    svg = render_svg("https://medtrace.test/p/7K2M9XQ4TB")
    assert svg.startswith("<svg") and "</svg>" in svg
