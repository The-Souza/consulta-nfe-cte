"""The portal lookup of the review (R14, R15): which invoices to check, what an answer changes, what it says."""

from collections.abc import Iterable

from conference.photo import Photo, SystemInfo
from utils.status import Tone

_CHECKING = ("Consultando o sistema…", Tone.NEUTRAL)
_NOTICES = {
    "not_found": ("Não encontrada no sistema.", Tone.WARNING),
    "approved": ("Já aprovada no sistema, não aceita imagem.", Tone.ERROR),
    "unavailable": ("Sistema indisponível agora. A data pode ser digitada.", Tone.CONNECTION),
}


def to_check(photos: Iterable[Photo], retry: bool = False) -> list[int]:
    """The invoices still without an answer, once each in order; with `retry` (the photo was opened), also
    those whose portal was unavailable (R14). Not after every read: with the portal down, each return to the
    window would ask for all of them again. A saved answer is not asked again when the app is reopened (R15)."""
    nfes: list[int] = []
    for photo in photos:
        if photo.discarded or photo.nfe is None or photo.nfe in nfes:
            continue
        if photo.system is None or (retry and photo.system.state == "unavailable"):
            nfes.append(photo.nfe)
    return nfes


def _answered(photo: Photo) -> bool:
    return photo.system is not None and photo.system.state != "unavailable"


def apply_answer(photos: Iterable[Photo], nfe: int, info: SystemInfo) -> list[str]:
    """Gives the answer to every photo that still has the invoice, and returns their names. A photo whose number
    changed while it was checked does not take it. One confirmed with a date the portal now replaces is reviewed
    again: the portal's date always wins (R14)."""
    changed = []
    for photo in photos:
        if photo.discarded or photo.nfe != nfe:
            continue
        if info.state == "unavailable" and _answered(photo):
            continue  # a portal that could not answer now does not wipe what it said before (a duplicate's)
        before = photo.date
        photo.system = info
        if photo.confirmed and photo.date != before:
            photo.confirmed = False
        changed.append(photo.name)
    return changed


def system_notice(photo: Photo, checking: bool) -> tuple[str, Tone] | None:
    """The line under the photo title. `checking` says whether an answer can still come (a session, not
    expired)."""
    if photo.nfe is None:
        return None
    system = photo.system
    if system is None:
        return _CHECKING if checking else None
    if system.state == "other":
        if system.status:
            return f"Status no sistema: {system.status}, não será enviado.", Tone.ERROR
        return "Status no sistema desconhecido, não será enviado.", Tone.ERROR
    return _NOTICES.get(system.state)
