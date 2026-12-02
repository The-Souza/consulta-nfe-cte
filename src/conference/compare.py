"""Texts and choices of "Comparar as duas" (R19): two photos with the same invoice number."""

from conference.names import shorten_middle
from conference.photo import Photo
from utils.status import Tone

_NAME_LENGTH = 40


def duplicate_notice(nfe: int, other: str) -> str:
    return (
        f"A NF-e {nfe} já está em outra foto ({shorten_middle(other, _NAME_LENGTH)}). "
        "Provavelmente o motorista mandou duas vezes."
    )


def _measured(*photos: Photo) -> bool:
    # A photo that could not be read keeps the default 0: there is nothing to compare it with
    return all(photo.sharpness > 0 for photo in photos)


def sharper(first: Photo, second: Photo) -> str | None:
    """The name of the sharper photo, None on a tie or when one of them was not measured.

    Both measures come from the whole upright photo at the same size (#38), with or without a QR code."""
    if not _measured(first, second) or first.sharpness == second.sharpness:
        return None
    return first.name if first.sharpness > second.sharpness else second.name


def sharpness_label(photo: Photo, other: Photo) -> tuple[str, Tone]:
    """The measure alone means nothing to the user: it is told against the other photo's."""
    if not _measured(photo, other):
        return "não medida", Tone.NEUTRAL
    best = sharper(photo, other)
    if best is None:
        return "igual à da outra", Tone.NEUTRAL
    return ("maior que a da outra", Tone.OK) if best == photo.name else ("menor que a da outra", Tone.WARNING)
