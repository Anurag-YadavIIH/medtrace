"""Helper for writing audit events."""

from medtrace.domain.models import Pack, ScanEvent, ScanEventType
from medtrace.repositories import EventRepository


def record(
    events: EventRepository, pack: Pack, event: ScanEventType, actor: str, note: str = ""
) -> None:
    events.add(ScanEvent(pack=pack, event=event, actor=actor, note=note))
