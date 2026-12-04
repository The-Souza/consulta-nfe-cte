"""The rules of the send step (Etapa 7): which photos go, in which order, and what each answer of the portal
means. Free of Tk and of the network: the worker calls the portal and applies these rules."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import Enum
from pathlib import Path

from conference.batch import Batch
from conference.dates import short
from conference.photo import Status
from conference.portal import APPROVED, PENDING, delivery_date


class Outcome(Enum):
    """The result of one invoice, in the order of the spec (R4)."""

    SENT = "Enviado"
    APPROVED = "Já aprovada"
    UNKNOWN_STATUS = "Status desconhecido"
    NOT_FOUND = "Não encontrada"
    REFUSED = "Recusada"  # PENDENTE, but the portal answered the upload with an error
    CONNECTION = "Falha de conexão"

    @property
    def label(self) -> str:
        return self.value

    @property
    def moves(self) -> bool:
        """The photo leaves the work folder (D2): the others stay where they were."""
        return self in (Outcome.SENT, Outcome.APPROVED)

    @property
    def retryable(self) -> bool:
        """"Tentar de novo" sends these again, starting with a new lookup (D4)."""
        return self in (Outcome.REFUSED, Outcome.CONNECTION)


@dataclass(frozen=True)
class Group:
    """One card of the send screen: the ready photos of a delivery date, in the list order."""

    day: date
    names: tuple[str, ...]


@dataclass(frozen=True)
class Item:
    """One photo to send: its name in the work folder, its invoice and the reviewed date of its group."""

    name: str
    nfe: int
    day: date


@dataclass(frozen=True)
class Result:
    item: Item
    outcome: Outcome
    day: date | None = None    # the date it went under, once the portal's was read
    detail: str | None = None  # the unknown status, or why it was refused
    notice: str | None = None  # "data do sistema: 15/11" (D3)
    filed: Path | None = None  # where the image went; None on SENT/APPROVED: the photo could not be moved (R5)


def retry_items(results: Iterable[Result]) -> list[Item]:
    """What "Tentar de novo" sends: only the failures (D4)."""
    return [result.item for result in results if result.outcome.retryable]


def send_items(batch: Batch, found: list[Group]) -> list[Item]:
    """The send queue: the groups in date order, each in its list order (R3)."""
    items = []
    for group in found:
        for name in group.names:
            nfe = batch.photo(name).nfe
            if nfe is not None:  # a ready photo always has one
                items.append(Item(name, nfe, group.day))
    return items


def groups(batch: Batch) -> tuple[list[Group], int]:
    """The ready photos by delivery date (the portal's when it has one, else the reviewed one), oldest first,
    and how many photos stay in the review (R1). Discarded photos count in neither."""
    by_day: dict[date, list[str]] = {}
    pending = 0
    for photo, status in batch.rows():
        if status is Status.READY and photo.date is not None:  # a ready photo always has one
            by_day.setdefault(photo.date, []).append(photo.name)
        else:
            pending += 1
    return [Group(day, tuple(names)) for day, names in sorted(by_day.items())], pending


def already_sent(batch: Batch, index: dict[int, date]) -> int:
    """How many ready photos have an invoice already in enviados/ or ja-aprovadas/ (R2): told in the summary,
    never held back, since the portal decides."""
    return sum(1 for photo, status in batch.rows() if status is Status.READY and photo.nfe in index)


def before_upload(oid: str | None, status: str) -> Outcome | None:
    """The answer of the lookup: an outcome that ends the invoice, or None when it is PENDENTE and the image
    goes (R4)."""
    if oid is None:
        return Outcome.NOT_FOUND
    if status == APPROVED:
        return Outcome.APPROVED
    if status != PENDING:
        return Outcome.UNKNOWN_STATUS
    return None


def send_day(details: dict, reviewed: date) -> date:
    """The date the invoice goes under: the portal's at send time, which the upload never overwrites, or the
    reviewed one when the portal has none (D3)."""
    return delivery_date(details) or reviewed


def date_notice(day: date, reviewed: date) -> str | None:
    """Said in the result when the portal's date is not the one the photo was grouped under (D3)."""
    return f"data do sistema: {short(day)}" if day != reviewed else None


def portal_date(day: date) -> str:
    """The delivery date as the upload sends it: noon UTC, as the old flow did, so it is the same day in
    Brazil."""
    return day.strftime("%Y-%m-%dT12:00:00.000Z")
