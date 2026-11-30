"""Texts of the review screen that depend on the photos (the UI only draws them)."""

from conference.batch import Chip, Summary
from conference.dates import short
from conference.names import shorten_middle
from conference.photo import Photo, Status
from utils.status import Tone

_MAX_DATES = 4
_DASH = "—"

# The badge colors of the design
_TONES = {
    Status.UNREAD: Tone.ERROR,
    Status.DUPLICATE: Tone.ERROR,
    Status.NO_DATE: Tone.WARNING,
    Status.TO_CHECK: Tone.INFO,
    Status.READY: Tone.OK,
    Status.DISCARDED: Tone.NEUTRAL,
}


# The dot of each chip, in the color of the statuses it shows; "Todas" has none.
_CHIP_TONES = {
    Chip.ATTENTION: Tone.ERROR,
    Chip.NO_DATE: Tone.WARNING,
    Chip.TO_CHECK: Tone.INFO,
    Chip.READY: Tone.OK,
}


def chip_tone(chip: Chip) -> Tone | None:
    return _CHIP_TONES.get(chip)


def selection_label(count: int) -> str:
    return _plural(count, "selecionada", "selecionadas")


def panel_title(photo: Photo) -> str:
    return f"NF-e {photo.nfe}" if photo.nfe is not None else "NF-e não lida"


def position_label(index: int | None, total: int) -> str:
    """The open photo's place in the filtered list, as its Nº: index is 0-based, None when it left the filter."""
    return f"{index + 1} de {total}" if index is not None else ""


def crop_label(has_strip: bool) -> str:
    return "Recorte pelo QR" if has_strip else "Foto inteira, sem QR"


def row_values(photo: Photo, status: Status, name_length: int = 33) -> tuple[str, str, str, str]:
    """NF-e, file name, date and status of a list row (R5)."""
    nfe = str(photo.nfe) if photo.nfe is not None else Status.UNREAD.label
    when = short(photo.date) if photo.date is not None else _DASH
    return nfe, shorten_middle(photo.name, name_length), when, status.label


def status_tone(status: Status) -> Tone:
    return _TONES[status]


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def _dates(summary: Summary) -> str:
    shown = ", ".join(short(d) for d in summary.ready_dates[:_MAX_DATES])
    hidden = len(summary.ready_dates) - _MAX_DATES
    return f"{shown} e mais {hidden}" if hidden > 0 else shown


def summary_parts(summary: Summary) -> tuple[str, str]:
    """The bottom bar text in two parts: the ready count (drawn in green) and the rest."""
    if not summary.ready and not summary.pending:
        return "", ""
    if summary.ready:
        ready, rest = _plural(summary.ready, "pronta", "prontas"), f" em {_dates(summary)}"
    else:
        ready, rest = "Nenhuma pronta", ""
    if summary.pending:
        fica = "fica" if summary.pending == 1 else "ficam"
        rest += f" · {_plural(summary.pending, 'pendente', 'pendentes')} {fica} na lista"
    return ready, rest


def send_label(ready: int) -> str:
    return f"Enviar {_plural(ready, 'canhoto', 'canhotos')}" if ready else "Enviar canhotos"
