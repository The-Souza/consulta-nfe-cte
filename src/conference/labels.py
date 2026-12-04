"""Texts of the review screen that depend on the photos (the UI only draws them)."""

from dataclasses import dataclass
import datetime as dt
from datetime import date

from conference.batch import Chip, ConfirmResult, DateResult, Summary
from conference.dates import full, short
from conference.names import shorten_middle
from conference.photo import Photo, Status
from image_pipeline.filename_hint import hint_from_filename
from utils.status import Tone

_MAX_DATES = 4
_MAX_SHORTCUTS = 9  # the 1–9 keys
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


def selection_label(count: int, hidden: int = 0) -> str:
    """With `hidden`, how many of them the filter hides: the batch actions apply to them too (#51)."""
    label = _plural(count, "selecionada", "selecionadas")
    return f"{label} · {hidden} fora do filtro" if hidden else label


def date_result_message(result: DateResult, value: date) -> str:
    """What "aplicar data" did, and what it left out and why (#51)."""
    if not result.changed:
        if result.locked == 1:
            return "Nenhuma foto mudou: ela tem data do sistema."
        if result.locked:
            return f"Nenhuma foto mudou: as {result.locked} têm data do sistema."
        return "Nenhuma foto mudou: todas já tinham essa data."
    message = f"Data {short(value)} aplicada em {_plural(result.changed, 'foto', 'fotos')}."
    if result.locked == 1:
        message += " 1 com data do sistema ficou como estava."
    elif result.locked:
        message += f" {result.locked} com data do sistema ficaram como estavam."
    return message


def confirm_result_message(result: ConfirmResult) -> str:
    """What "Marcar conferidas" did, and what it left out and why (#51)."""
    parts = []
    if result.confirmed == 1:
        parts.append("1 foto marcada como conferida.")
    elif result.confirmed:
        parts.append(f"{result.confirmed} fotos marcadas como conferidas.")
    if result.incomplete:
        verb = "ficou" if result.incomplete == 1 else "ficaram"
        parts.append(f"{result.incomplete} {verb} de fora: falta NF-e ou data.")
    if result.duplicates:
        what = "é duplicata" if result.duplicates == 1 else "são duplicatas"
        parts.append(f"{result.duplicates} {what}: compare antes de confirmar.")
    return " ".join(parts) or "Nenhuma foto mudou: todas já estavam conferidas."


def panel_title(photo: Photo) -> str:
    return f"NF-e {photo.nfe}" if photo.nfe is not None else "NF-e não lida"


def position_label(index: int | None, total: int) -> str:
    """The open photo's place in the filtered list, as its Nº: index is 0-based, None when it left the filter."""
    return f"{index + 1} de {total}" if index is not None else ""


# Where the number came from (R11): a valid QR key needs only an Enter, an OCR read must be checked.
_NFE_ORIGINS = {
    "qr": ("QR code · chave válida", Tone.OK),
    "ocr": ("lida pelo OCR, confira", Tone.WARNING),
    "typed": ("corrigida", Tone.NEUTRAL),
}


def nfe_origin(photo: Photo) -> tuple[str, Tone]:
    if photo.nfe is None:
        return "não lida", Tone.ERROR
    # An unknown or missing origin (a progress file edited by hand) is a number to check, not a broken screen.
    return _NFE_ORIGINS.get(photo.nfe_source or "ocr", _NFE_ORIGINS["ocr"])


def date_origin(photo: Photo) -> tuple[str, Tone]:
    """Where the date came from (R12, R14): the portal's is locked, a missing one is the next thing to type."""
    if photo.date_source == "system":
        return "do sistema, não é alterada", Tone.INFO
    if photo.date_source == "typed":
        return "digitada", Tone.NEUTRAL
    return "falta", Tone.WARNING


def hint_label(name: str) -> str | None:
    """When the photo was received, from its file name (R13): the delivery was on that day or before."""
    hint = hint_from_filename(name)
    return hint.label() if hint else None


@dataclass(frozen=True)
class Fields:
    """What the fields of the open photo show (R11–R13)."""

    nfe: str
    nfe_origin: tuple[str, Tone]
    nfe_alert: bool  # red border: unread or duplicate
    date: str
    date_origin: tuple[str, Tone]
    date_locked: bool  # the portal's date: read-only, blue border (R14)
    batch_dates: tuple[dt.date, ...]  # the buttons, matching the 1–9 shortcuts; `date` is the field above
    hint: str | None


def fields_of(photo: Photo, status: Status, batch_dates: list[date]) -> Fields:
    return Fields(
        nfe=str(photo.nfe) if photo.nfe is not None else "",
        nfe_origin=nfe_origin(photo),
        nfe_alert=status in (Status.UNREAD, Status.DUPLICATE),
        date=full(photo.date) if photo.date is not None else "",
        date_origin=date_origin(photo),
        date_locked=photo.date_locked,
        batch_dates=tuple(batch_dates[:_MAX_SHORTCUTS]),
        hint=hint_label(photo.name),
    )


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
