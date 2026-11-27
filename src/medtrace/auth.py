"""Staff sign-in for the prototype: one shared PIN, kept in a signed session cookie.

Patients never sign in. The same sticker URL shows the patient page to everyone and the
pharmacist screen to a signed-in staff phone.
"""

from __future__ import annotations

import hmac
from typing import Annotated
from urllib.parse import quote

from fastapi import Depends, Request

STAFF_KEY = "staff"
PIN_HEADER = "X-Staff-Pin"


class LoginRequiredError(Exception):
    """Raised by ``require_staff``; turned into a 401 (API) or a login redirect (pages)."""

    def __init__(self, next_path: str) -> None:
        super().__init__("Staff sign-in required.")
        self.next_path = next_path


def pin_matches(request: Request, pin: str) -> bool:
    expected: str = request.app.state.staff_pin
    return hmac.compare_digest(pin.strip().encode(), expected.encode())


def is_staff(request: Request) -> bool:
    if request.session.get(STAFF_KEY) is True:
        return True
    header = request.headers.get(PIN_HEADER)
    return header is not None and pin_matches(request, header)


def sign_in(request: Request) -> None:
    request.session[STAFF_KEY] = True


def sign_out(request: Request) -> None:
    request.session.clear()


def safe_next(path: str | None) -> str:
    """Only allow redirects back into this site, never to another host."""
    if not path or not path.startswith("/") or path.startswith("//") or "\\" in path:
        return "/"
    return path


def login_url(next_path: str) -> str:
    return f"/login?next={quote(next_path, safe='')}"


def require_staff(request: Request) -> None:
    if not is_staff(request):
        target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        raise LoginRequiredError(target)


StaffDep = Annotated[None, Depends(require_staff)]
