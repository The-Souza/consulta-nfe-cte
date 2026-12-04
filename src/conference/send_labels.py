"""Texts of the send step (Etapa 7) that depend on the photos and the results (the UI only draws them)."""

from datetime import date

from conference.dates import full, short
from conference.send import Group
from conference.send_run import Phase
from utils.status import Tone

_MAX_FAILED = 5  # invoices named in the end text; the rest are counted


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


def headline(phase: Phase, failed: int) -> str:
    if phase is Phase.RUNNING:
        return "Enviando canhotos…"
    if phase is Phase.PAUSING:
        return "Pausando…"
    if phase is Phase.PAUSED:
        return "Envio pausado"
    if phase is Phase.STOPPED:
        return "Envio interrompido"  # its failures are listed below the table
    return f"Envio concluído, com {_plural(failed, 'falha', 'falhas')}" if failed else "Envio concluído"


def back_text(pending: int) -> str:
    """The way back to the review at the end: to the pending photos, or to the failures when only they stayed."""
    if not pending:
        return "Voltar à conferência"
    return "Voltar à 1 pendente" if pending == 1 else f"Voltar às {pending} pendentes"


def subline(phase: Phase, remaining: int) -> str | None:
    """Below the headline: a warning while it runs, and at the end what stays in the review."""
    if phase not in (Phase.DONE, Phase.STOPPED):
        return "não feche o app durante o envio"
    if not remaining:
        return None
    stays = "continua" if remaining == 1 else "continuam"
    return f"{_plural(remaining, 'foto', 'fotos')} {stays} na conferência"


def totals_text(sent: int, approved: int, failed: int) -> str:
    return (f"{_plural(sent, 'enviado', 'enviados')} · {_plural(approved, 'já aprovada', 'já aprovadas')}"
            f" · {failed} com falha")


def fail_text(nfes: list[int]) -> str | None:
    """At the end, the invoices that stayed in the folder."""
    if not nfes:
        return None
    if len(nfes) == 1:
        return f"NF-e {nfes[0]} não foi enviada."
    shown = [str(nfe) for nfe in nfes[:_MAX_FAILED]]
    hidden = len(nfes) - len(shown)
    listed = f"{', '.join(shown)} e mais {hidden}" if hidden else f"{', '.join(shown[:-1])} e {shown[-1]}"
    return f"NF-e {listed} não foram enviadas."


def already_sent_note(count: int) -> str | None:
    """R2: told, not held back."""
    if not count:
        return None
    if count == 1:
        return "1 já aparece como enviada · o portal decide"
    return f"{count} já aparecem como enviadas · o portal decide"


def sent_notice(nfe: int | None, index: dict[int, date], today: date) -> tuple[str, Tone] | None:
    """R2 in the panel: the invoice is already in enviados/ or ja-aprovadas/. A warning only: the portal decides."""
    day = index.get(nfe) if nfe is not None else None
    if day is None:
        return None
    return f"Já enviada em {short(day) if day.year == today.year else full(day)}.", Tone.WARNING


def panel_notice(sent: tuple[str, Tone] | None, portal: tuple[str, Tone] | None) -> tuple[str, Tone] | None:
    """The one line under the photo title: an invoice already filed takes the place of the portal's notice, except
    the red one, which says the photo will not go."""
    if portal is not None and portal[1] is Tone.ERROR:
        return portal
    return sent or portal
