"""QR payload: pack IDs, encoded and signed sticker URLs, parsing and SVG rendering.

No database access, so everything here is trivial to unit test.

Sticker URL format (see ADR 0001)::

    https://<host>/p/<uid>?d=<payload>&s=<signature>

``payload`` is base64url of ``batch|mfgYYMM|expYYMM|mrp_paise|units``, so a pharmacy can
read every billing field even without reaching our server. ``signature`` is an HMAC over
``uid|payload``, so a sticker with any field changed is rejected.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import io
import re
import secrets
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlparse

import segno

from medtrace.domain.errors import SignatureError

if TYPE_CHECKING:
    from medtrace.domain.models import Batch

# Crockford base32 alphabet: no I, L, O, U, so IDs are easy to read aloud and type.
_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
UID_LENGTH = 10
_UID_RE = re.compile(rf"^[{_CROCKFORD}]{{{UID_LENGTH}}}$")
_SEP = "|"


def new_pack_uid() -> str:
    """Random 50-bit ID. Unguessable, so patient pages cannot be enumerated."""
    return "".join(secrets.choice(_CROCKFORD) for _ in range(UID_LENGTH))


def is_valid_uid(value: str) -> bool:
    return bool(_UID_RE.match(value))


def _yymm(d: date) -> str:
    return f"{d.year % 100:02d}{d.month:02d}"


@dataclass(frozen=True, slots=True)
class StickerData:
    """The billing fields encoded inside every sticker. Dates are kept to the month,
    which is how they are printed on Indian medicine packs."""

    batch_no: str
    mfg: str  # YYMM
    exp: str  # YYMM
    mrp_paise: int
    units: int

    @classmethod
    def from_batch(cls, batch: Batch) -> StickerData:
        return cls(
            batch_no=batch.batch_no,
            mfg=_yymm(batch.mfg_date),
            exp=_yymm(batch.expiry_date),
            mrp_paise=batch.mrp_paise,
            units=batch.units_per_pack,
        )

    def encode(self) -> str:
        raw = _SEP.join(
            [self.batch_no, self.mfg, self.exp, str(self.mrp_paise), str(self.units)]
        ).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    @classmethod
    def decode(cls, payload: str) -> StickerData:
        try:
            padded = payload + "=" * (-len(payload) % 4)
            parts = base64.urlsafe_b64decode(padded.encode()).decode().split(_SEP)
            batch_no, mfg, exp, mrp, units = parts
            return cls(batch_no, mfg, exp, int(mrp), int(units))
        except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
            raise SignatureError("Sticker data is damaged or not a MedTrace code.") from exc

    @property
    def mrp_rupees(self) -> str:
        return f"{self.mrp_paise // 100}.{self.mrp_paise % 100:02d}"

    @property
    def exp_display(self) -> str:
        return f"{self.exp[2:]}/20{self.exp[:2]}"

    @property
    def mfg_display(self) -> str:
        return f"{self.mfg[2:]}/20{self.mfg[:2]}"


def sign(key: bytes, uid: str, payload: str, length: int) -> str:
    digest = hmac.new(key, f"{uid}{_SEP}{payload}".encode(), hashlib.sha256).digest()
    return base64.b32encode(digest).decode().rstrip("=")[:length]


def build_url(base_url: str, uid: str, data: StickerData, key: bytes, sig_length: int) -> str:
    payload = data.encode()
    sig = sign(key, uid, payload, sig_length)
    return f"{base_url.rstrip('/')}/p/{uid}?d={payload}&s={sig}"


@dataclass(frozen=True, slots=True)
class ScannedCode:
    """What we could read from a scanned sticker or a typed pack ID."""

    uid: str
    payload: str | None = None
    signature: str | None = None

    @property
    def is_signed(self) -> bool:
        return self.signature is not None and self.payload is not None


def parse_scan(raw: str) -> ScannedCode:
    """Accept a full sticker URL or a bare UID typed by hand."""
    text = raw.strip()
    if is_valid_uid(text.upper()):
        return ScannedCode(uid=text.upper())

    parsed = urlparse(text)
    match = re.search(r"/p/([0-9A-Za-z]+)/?$", parsed.path)
    if not match or not is_valid_uid(match.group(1).upper()):
        raise SignatureError("This QR code is not a MedTrace sticker.")
    params = parse_qs(parsed.query)

    def first(name: str) -> str | None:
        values = params.get(name)
        return values[0] if values else None

    return ScannedCode(uid=match.group(1).upper(), payload=first("d"), signature=first("s"))


def decode_verified(code: ScannedCode, key: bytes) -> StickerData:
    """Decode a signed sticker without any database: what a pharmacy app does offline."""
    if code.payload is None or code.signature is None:
        raise SignatureError("This code carries no sticker data.")
    expected = sign(key, code.uid, code.payload, len(code.signature))
    if not hmac.compare_digest(expected, code.signature):
        raise SignatureError("Sticker signature is invalid. Possible fake.")
    return StickerData.decode(code.payload)


@dataclass(frozen=True, slots=True)
class QrSigner:
    """Bundles the settings needed to build and verify sticker URLs."""

    base_url: str
    key: bytes
    sig_length: int = 10

    def url_for(self, uid: str, batch: Batch) -> str:
        return build_url(
            self.base_url, uid, StickerData.from_batch(batch), self.key, self.sig_length
        )

    def verify(self, code: ScannedCode, batch: Batch) -> StickerData | None:
        """Check a scanned sticker against our records.

        Returns the decoded data for a signed sticker, ``None`` for a bare typed UID
        (the database lookup itself proves the pack exists). Raises ``SignatureError``
        for a forged sticker or one whose details differ from the batch.
        """
        if not code.is_signed:
            return None
        data = decode_verified(code, self.key)
        if data != StickerData.from_batch(batch):
            raise SignatureError("Sticker details do not match our records. Possible fake.")
        return data


def render_svg(data: str, scale: int = 3) -> str:
    """Render ``data`` as an inline SVG QR code (medium error correction)."""
    qr = segno.make(data, error="m", micro=False)
    buffer = io.BytesIO()
    qr.save(buffer, kind="svg", scale=scale, border=1, xmldecl=False, svgns=True, omitsize=True)
    return buffer.getvalue().decode()


def qr_version(data: str) -> int:
    """QR symbol version (1 to 40) for ``data``; lower means a smaller, easier scan."""
    return int(segno.make(data, error="m", micro=False).version)
