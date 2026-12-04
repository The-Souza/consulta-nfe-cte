"""The photos of one review: filters, batch dates, confirmation, navigation and duplicates.

It only changes the photos in memory: moving files (discarding) is up to the caller.
"""

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Literal

from conference.photo import Photo, Status, status_of


class Chip(Enum):
    ALL = "Todas"
    ATTENTION = "Atenção"
    NO_DATE = "Sem data"
    TO_CHECK = "A conferir"
    READY = "Prontas"

    @property
    def label(self) -> str:
        return self.value


_CHIP_STATUSES = {
    Chip.ATTENTION: {Status.UNREAD, Status.DUPLICATE},
    Chip.NO_DATE: {Status.NO_DATE},
    Chip.TO_CHECK: {Status.TO_CHECK},
    Chip.READY: {Status.READY},
}


def neighbors(names: list[str], name: str, before: int = 2, after: int = 3) -> list[str]:
    """The photos around `name` in the list, closest first and the next one before the previous: the review
    usually moves down, so those are prepared first."""
    if name not in names:
        return []
    at = names.index(name)
    following = names[at + 1:at + 1 + after]
    previous = names[max(at - before, 0):at][::-1]
    mixed = []
    for step in range(max(len(following), len(previous))):
        mixed += following[step:step + 1] + previous[step:step + 1]
    return mixed


def step_from(shown: list[str], everything: list[str], current: str | None, offset: int) -> str | None:
    """The photo ↑/↓ (offset -1/+1) opens in the filtered list `shown`, or None at its ends.

    The open photo may have left the filter (it got a date while "Sem data" is on): the step then goes on
    from its place among `everything`, in name order, so the review does not jump back to the top.
    """
    if not shown:
        return None
    if current is None:
        return shown[0]
    if current in shown:
        at = shown.index(current) + offset
        return shown[at] if 0 <= at < len(shown) else None
    order = {name: index for index, name in enumerate(everything)}
    place = order.get(current, -1)
    if offset > 0:
        return next((name for name in shown if order.get(name, -1) > place), None)
    return next((name for name in reversed(shown) if order.get(name, -1) < place), None)


def reloaded(
    on_screen: Iterable[Photo], known: Iterable[Photo], listed: Iterable[str], confirmed_before: Collection[str] = (),
) -> list[Photo]:
    """The photos of a reload of the folder, which worked on copies of those on screen (#47).

    An unchanged photo keeps the object on screen, with what the user typed while the folder was read. One that
    is being read again stays until it arrives, so the open photo does not move (#59). One gone from the folder
    is dropped. A photo saved without a hash takes the reloaded copy, whose confirmation reconcile took away.

    A copy reconcile could not hash (file locked by an antivirus or a sync client) comes back unconfirmed: the
    photo on screen loses its confirmation too, keeping what was typed. Only a photo confirmed when the copies
    were made (`confirmed_before`) can tell that apart from a confirmation given during the read, which stays.

    `on_screen` includes the discarded photos: one discarded during the read stays discarded whatever the read
    found for it (#68), and is kept even once its file left the folder, so a late read of it is ignored too.
    """
    known = list(known)
    current = {photo.name: photo for photo in on_screen}
    discarded = {photo.name: photo for photo in current.values() if photo.discarded}
    photos = []
    for photo in known:
        kept = current.get(photo.name)
        if kept is not None and kept.discarded:
            if not _same_file(kept, photo):
                del discarded[photo.name]  # another file under the discarded name: it is reviewed (#75)
                photos.append(photo)
            continue
        if kept is not None and kept.file_hash != "" and kept.file_hash == photo.file_hash:
            if photo.name in confirmed_before and not photo.confirmed:
                kept.confirmed = False
            photos.append(kept)
        else:
            photos.append(photo)
    known_names = {photo.name for photo in known}
    being_read = set(listed) - known_names
    photos += [photo for name, photo in current.items() if name in being_read and not photo.discarded]
    return [*discarded.values(), *photos]


def _same_file(discarded: Photo, read: Photo) -> bool:
    """Whether a read is of the file that was discarded: the same content, or no hash at all (the file went to
    descartadas/ before it was read, so the read failed)."""
    return read.file_hash in ("", discarded.file_hash)


class MissingField(Exception):
    """A photo cannot be confirmed without an invoice number and a date."""

    def __init__(self, field: Literal["nfe", "date"]):
        super().__init__(field)
        self.field = field


class DuplicateUnresolved(Exception):
    """A duplicate is resolved first ("Comparar as duas"), so it is clear which photo belongs to the invoice."""


@dataclass(frozen=True)
class DateResult:
    """What "aplicar data" did (#51): photos whose date changed, and those skipped for their system date."""

    changed: int
    locked: int
    # The screen keeps the whole selection after a batch date: "Marcar conferidas" on the same photos is next
    changed_names: tuple[str, ...] = field(default=(), compare=False)


@dataclass(frozen=True)
class ConfirmResult:
    """What "Marcar conferidas" did (#51): photos confirmed, and those left out (already ready ones are not)."""

    confirmed: int
    incomplete: int  # missing the invoice number or the date
    duplicates: int  # compared first
    changed_names: tuple[str, ...] = field(default=(), compare=False)  # they leave the selection (#78)


@dataclass(frozen=True)
class Summary:
    ready: int
    ready_dates: list[date]
    pending: int


class Batch:
    def __init__(self, photos: Iterable[Photo] = ()):
        self._photos: dict[str, Photo] = {}
        for photo in photos:
            self.add(photo)

    def __len__(self) -> int:
        return len(self._photos)

    def add(self, photo: Photo) -> None:
        """Adds a photo, or replaces the one with the same name, keeping the name order."""
        self._photos[photo.name] = photo
        self._photos = dict(sorted(self._photos.items(), key=lambda item: item[0].casefold()))

    def photo(self, name: str) -> Photo:
        return self._photos[name]

    def ignores_read(self, photo: Photo) -> bool:
        """A read that arrives for a photo discarded meanwhile, of the same file: the screen decided, a read in the
        background does not undo it (#68). Another file under that name is a new photo (#75)."""
        existing = self._photos.get(photo.name)
        return existing is not None and existing.discarded and _same_file(existing, photo)

    def all_photos(self) -> list[Photo]:
        """Every photo, the discarded ones too, in name order."""
        return list(self._photos.values())

    def visible(self) -> list[Photo]:
        """The photos still in the review, in name order."""
        return [photo for photo in self._photos.values() if not photo.discarded]

    def duplicates(self) -> dict[int, list[str]]:
        by_nfe: dict[int, list[str]] = {}
        for photo in self.visible():
            if photo.nfe is not None:
                by_nfe.setdefault(photo.nfe, []).append(photo.name)
        return {nfe: names for nfe, names in by_nfe.items() if len(names) > 1}

    def duplicate_of(self, name: str) -> str | None:
        """The photo "Comparar as duas" sets beside `name` (R19): the first other one with its invoice number, in
        name order. With three or more, the next pair is compared once this one is resolved."""
        photo = self._photos[name]
        names = self.duplicates().get(photo.nfe, []) if photo.nfe is not None else []
        return next((other for other in names if other != name), None)

    def _duplicated_names(self) -> set[str]:
        return {name for names in self.duplicates().values() for name in names}

    def status(self, name: str) -> Status:
        return status_of(self._photos[name], name in self._duplicated_names())

    def _statuses(self) -> dict[str, Status]:
        duplicated = self._duplicated_names()
        return {photo.name: status_of(photo, photo.name in duplicated) for photo in self.visible()}

    def rows(self, chip: Chip = Chip.ALL) -> list[tuple[Photo, Status]]:
        """The visible photos of a chip with their status, in name order: the duplicates are worked out once."""
        statuses = self._statuses()
        return [
            (photo, statuses[photo.name]) for photo in self.visible()
            if chip is Chip.ALL or statuses[photo.name] in _CHIP_STATUSES[chip]
        ]

    def filtered(self, chip: Chip) -> list[Photo]:
        if chip is Chip.ALL:
            return self.visible()
        statuses = self._statuses()
        return [photo for photo in self.visible() if statuses[photo.name] in _CHIP_STATUSES[chip]]

    def counts(self) -> dict[Chip, int]:
        statuses = list(self._statuses().values())
        counts = {chip: sum(status in wanted for status in statuses) for chip, wanted in _CHIP_STATUSES.items()}
        return {Chip.ALL: len(statuses), **counts}

    def batch_dates(self) -> list[date]:
        """The dates already used in the review, oldest first: the 1–9 shortcuts use the first nine."""
        return sorted({photo.date for photo in self.visible() if photo.date is not None})

    def apply_date(self, names: Iterable[str], value: date) -> DateResult:
        """Types `value` on the given photos, skipping those with a system date (R8)."""
        changed: list[str] = []
        locked = 0
        for name in names:
            photo = self._photos[name]
            if photo.discarded or photo.typed_date == value and not photo.date_locked:
                continue
            if photo.date_locked:
                locked += 1
                continue
            photo.set_typed_date(value)
            changed.append(name)
        return DateResult(len(changed), locked, tuple(sorted(changed, key=str.casefold)))

    def confirm(self, name: str) -> None:
        photo = self._photos[name]
        if photo.nfe is None:
            raise MissingField("nfe")
        if name in self._duplicated_names():
            raise DuplicateUnresolved(name)
        if photo.date is None:
            raise MissingField("date")
        photo.confirmed = True

    def confirm_many(self, names: Iterable[str]) -> ConfirmResult:
        """Confirms the photos that have an invoice number and a date and are not duplicates: which photo of
        a duplicate stays is decided when comparing them. Ready ones are neither confirmed again nor counted."""
        statuses = self._statuses()
        confirmed: list[str] = []
        incomplete = duplicates = 0
        for name in names:
            status = statuses.get(name)
            if status is Status.TO_CHECK:
                self._photos[name].confirmed = True
                confirmed.append(name)
            elif status in (Status.UNREAD, Status.NO_DATE):
                incomplete += 1
            elif status is Status.DUPLICATE:
                duplicates += 1
        return ConfirmResult(len(confirmed), incomplete, duplicates, tuple(sorted(confirmed, key=str.casefold)))

    def next_pending(self, after: str | None, shown: Sequence[str] = ()) -> str | None:
        """The next photo that is not ready, after `after` and wrapping around; `after` itself comes last.

        The list on screen (`shown`, the filter) is searched first (R16), then the whole review. `after` may have
        left the filter (just confirmed) or be discarded (the user discarded it): its place in the name order
        still counts, so the review goes on from there and not from the top.
        """
        statuses = self._statuses()
        order = {name: index for index, name in enumerate(self._photos)}
        place = order.get(after, -1) if after is not None else -1
        for names in (list(shown), list(self._photos)):
            rotated = [n for n in names if order.get(n, -1) > place] + [n for n in names if order.get(n, -1) <= place]
            for name in rotated:
                if name in statuses and statuses[name] is not Status.READY:
                    return name
        return None

    def discard(self, name: str) -> None:
        self._photos[name].discarded = True

    def drop(self, names: Iterable[str]) -> None:
        """Takes photos out of the review without discarding them (their files are read again later)."""
        for name in names:
            self._photos.pop(name, None)

    def keep(self, name: str, other: str) -> None:
        """Keeps `name` and discards `other`, its duplicate.

        Both share the invoice number, so the portal lookup of the discarded one moves over when the kept one
        has none yet, and so does its typed date when the kept one still has no date. The kept photo goes
        back to "to check": a confirmation given while it was a duplicate did not decide which photo belongs
        to the invoice.
        """
        kept, dropped = self._photos[name], self._photos[other]
        dropped.discarded = True
        if kept.system is None and dropped.system is not None:
            kept.system = dropped.system
        if kept.date is None and dropped.typed_date is not None:
            kept.set_typed_date(dropped.typed_date)
        kept.confirmed = False

    def wrong_number(self, name: str) -> None:
        self._photos[name].set_nfe(None)

    def summary(self) -> Summary:
        statuses = self._statuses()
        ready = [self._photos[name] for name, status in statuses.items() if status is Status.READY]
        return Summary(
            ready=len(ready),
            ready_dates=sorted({photo.date for photo in ready if photo.date is not None}),  # a ready photo has one
            pending=len(statuses) - len(ready),
        )
