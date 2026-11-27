"""Official drug label text from openFDA (U.S. FDA structured product labels).

Used only to pre-fill the medicine information form. A pharmacist reviews and edits the
text before it is saved and shown to patients, because openFDA itself says its data must
not be relied on for medical decisions without review.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import httpx

from medtrace.domain.errors import NotFoundError, ValidationError

OPENFDA_URL = "https://api.fda.gov/drug/label.json"
DAILYMED_URL = "https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid={set_id}"
MAX_CHARS = 700

# Indian generic names that differ from U.S. label names.
US_NAMES = {
    "paracetamol": "acetaminophen",
    "salbutamol": "albuterol",
    "adrenaline": "epinephrine",
    "noradrenaline": "norepinephrine",
    "frusemide": "furosemide",
    "glibenclamide": "glyburide",
    "lignocaine": "lidocaine",
    "pethidine": "meperidine",
}

_HEADINGS = re.compile(
    r"^\s*(\d+(\.\d+)?\s*)?(indications?\s*(and|&)\s*usage|uses?|purpose|dosage\s*(and|&)\s*"
    r"administration|directions|warnings?(\s*and\s*precautions)?|adverse\s*reactions|"
    r"stop\s*use\s*and\s*ask\s*a\s*doctor\s*if|do\s*not\s*use)\s*[:.]?\s*",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class LabelInfo:
    uses: str
    dosage: str
    side_effects: str
    warnings: str
    source: str
    source_url: str


def us_name(generic_name: str) -> str:
    name = generic_name.split("(")[0].strip().lower()
    return US_NAMES.get(name, name)


def _clean(parts: list[str] | None) -> str:
    if not parts:
        return ""
    text = re.sub(r"\s+", " ", " ".join(parts)).strip()
    text = _HEADINGS.sub("", text, count=1)
    if len(text) <= MAX_CHARS:
        return text
    cut = text[:MAX_CHARS]
    end = cut.rfind(". ")
    return (cut[: end + 1] if end > MAX_CHARS // 2 else cut.rstrip()) + " …"


def parse_label(result: dict[str, Any], query_name: str) -> LabelInfo:
    def field(*names: str) -> str:
        for name in names:
            text = _clean(result.get(name))
            if text:
                return text
        return ""

    set_id = str(result.get("set_id", ""))
    return LabelInfo(
        uses=field("indications_and_usage", "purpose"),
        dosage=field("dosage_and_administration"),
        side_effects=field("adverse_reactions", "stop_use"),
        warnings=field("boxed_warning", "warnings_and_cautions", "warnings", "do_not_use"),
        source=f"U.S. FDA drug label for {query_name} (openFDA), reviewed by clinic pharmacist",
        source_url=DAILYMED_URL.format(set_id=set_id) if set_id else "",
    )


class DrugInfoClient:
    def __init__(self, http: httpx.Client | None = None, enabled: bool = True) -> None:
        self._http = http or httpx.Client(timeout=8.0)
        self._enabled = enabled

    def fetch(self, generic_name: str) -> LabelInfo:
        if not self._enabled:
            raise ValidationError("Official label lookup is turned off on this server.")
        name = us_name(generic_name)
        if not re.fullmatch(r"[a-z0-9 \-]+", name):
            raise ValidationError("Use the plain generic name, for example 'paracetamol'.")
        params = {"search": f'openfda.generic_name:"{name}"', "limit": "1"}
        try:
            response = self._http.get(OPENFDA_URL, params=params)
        except httpx.HTTPError as exc:
            raise ValidationError("Could not reach openFDA. Try again in a minute.") from exc
        if response.status_code == httpx.codes.NOT_FOUND:
            raise NotFoundError(f"No official label found for '{generic_name}'.")
        if response.status_code != httpx.codes.OK:
            raise ValidationError("openFDA did not answer properly. Try again later.")
        results = response.json().get("results") or []
        if not results:
            raise NotFoundError(f"No official label found for '{generic_name}'.")
        return parse_label(results[0], name)
