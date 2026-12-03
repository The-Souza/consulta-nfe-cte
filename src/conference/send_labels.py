"""Texts of the send step (Etapa 7) that depend on the photos and the results (the UI only draws them)."""

from conference.dates import full
from conference.send import Group


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def summary_title(count: int) -> str:
    return f"Enviar {_plural(count, 'canhoto', 'canhotos')}?"


def group_line(group: Group) -> tuple[str, str]:
    """A delivery date of the summary and how many photos go under it (R1)."""
    return full(group.day), _plural(len(group.names), "canhoto", "canhotos")


def pending_note(pending: int) -> str | None:
    if not pending:
        return None
    stays = "fica" if pending == 1 else "ficam"
    return f"{_plural(pending, 'pendente', 'pendentes')} {stays} na conferência"


def already_sent_note(count: int) -> str | None:
    """R2: told, not held back."""
    if not count:
        return None
    if count == 1:
        return "1 já aparece como enviada · o portal decide"
    return f"{count} já aparecem como enviadas · o portal decide"
