"""What the send screen shows while a send runs (R7–R9 of Etapa 7): the cards by delivery date, the table of
one date and the totals, from the queue and the results so far. Free of Tk: the screen only draws it."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from conference.dates import full
from conference.send import Group, Item, Outcome, Result
from utils.status import Tone


class Phase(Enum):
    RUNNING = "running"
    PAUSING = "pausing"  # "Pausar" clicked: the invoice under way still ends
    PAUSED = "paused"
    DONE = "done"
    STOPPED = "stopped"  # ended before the queue did: session lost or an unexpected error


@dataclass(frozen=True)
class Card:
    """One delivery date on the left of the screen."""

    day: str
    state: str
    tone: Tone
    done: int
    total: int
    detail: str


@dataclass(frozen=True)
class Row:
    """One invoice in the table of the selected date."""

    n: int
    nfe: str
    label: str
    tone: Tone
    detail: str
    current: bool  # the one being sent


_TONES = {
    Outcome.SENT: Tone.OK,
    Outcome.APPROVED: Tone.NEUTRAL,
    Outcome.UNKNOWN_STATUS: Tone.WARNING,
    Outcome.NOT_FOUND: Tone.ERROR,
    Outcome.REFUSED: Tone.ERROR,
    Outcome.CONNECTION: Tone.CONNECTION,
}
_STAYS = " · continua na pasta"
_INTERRUPTED = "o envio parou antes desta NF-e"


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


class SendRun:
    """`found` and `items` as the summary sent them; `root` is the work folder, to show where each image went."""

    def __init__(self, found: list[Group], items: list[Item], root: Path):
        self._groups = found
        self._items = list(items)
        self._root = root
        self._group_of = {name: index for index, group in enumerate(found) for name in group.names}
        self._by_name = {item.name: item for item in items}
        self._queue = list(items)  # what this round sends, in order: everything, or the failures on a retry
        self._results: dict[str, Result] = {}
        self._session_lost = False

    @property
    def dates(self) -> int:
        """How many cards: one per delivery date."""
        return len(self._groups)

    @property
    def total(self) -> int:
        return len(self._items)

    @property
    def finished(self) -> int:
        return len(self._results)

    @property
    def current(self) -> Item | None:
        """The invoice the worker is on, or would go on with after a pause."""
        return next((item for item in self._queue if item.name not in self._results), None)

    @property
    def current_group(self) -> int | None:
        item = self.current
        return self._group_of[item.name] if item is not None else None

    def record(self, result: Result) -> None:
        self._results[result.item.name] = result

    def totals(self) -> tuple[int, int, int]:
        """Sent, already approved and failed (everything that stayed in the folder)."""
        outcomes = [result.outcome for result in self._results.values()]
        sent = outcomes.count(Outcome.SENT)
        approved = outcomes.count(Outcome.APPROVED)
        return sent, approved, len(outcomes) - sent - approved

    def failed_nfes(self) -> list[int]:
        return [item.nfe for item in self._items
                if item.name in self._results and not self._results[item.name].outcome.moves]

    @property
    def can_retry(self) -> bool:
        # With the session lost, a retry would fail again at once: the user logs in again first
        return not self._session_lost and any(result.outcome.retryable for result in self._results.values())

    def lose_session(self) -> None:
        self._session_lost = True

    def retry(self) -> list[Item]:
        """The failures "Tentar de novo" sends (D4): back in the queue, waiting."""
        again = [item for item in self._items
                 if item.name in self._results and self._results[item.name].outcome.retryable]
        for item in again:
            del self._results[item.name]
        self._queue = again
        return again

    def interrupt(self) -> list[Result]:
        """The send ended before the queue did (session lost, an error): what was left never reached the portal
        and counts as a connection failure, so the end text and "Tentar de novo" cover it."""
        left = [Result(item, Outcome.CONNECTION, detail=_INTERRUPTED)
                for item in self._queue if item.name not in self._results]
        for result in left:
            self.record(result)
        return left

    def card(self, index: int, phase: Phase) -> Card:
        group = self._groups[index]
        results = [self._results[name] for name in group.names if name in self._results]
        done, total = len(results), len(group.names)
        failed = sum(1 for result in results if not result.outcome.moves)
        approved = sum(1 for result in results if result.outcome is Outcome.APPROVED)
        if done == total:
            state, tone = (f"{failed} com falha", Tone.WARNING) if failed else ("Concluído", Tone.OK)
        elif self.current_group == index and phase in (Phase.RUNNING, Phase.PAUSING):
            state, tone = f"Enviando {done} de {total}", Tone.INFO
        elif done:
            state, tone = f"{done} de {total}", Tone.INFO
        else:
            state, tone = "Na fila", Tone.NEUTRAL
        detail = _plural(total, "canhoto", "canhotos")
        if approved:
            detail += f" · {approved} já aprovada" if approved == 1 else f" · {approved} já aprovadas"
        return Card(full(group.day), state, tone, done, total, detail)

    def rows(self, index: int, phase: Phase) -> list[Row]:
        sending = self.current if phase in (Phase.RUNNING, Phase.PAUSING) else None
        rows = []
        for n, name in enumerate(self._groups[index].names, start=1):
            item = self._by_name[name]
            result = self._results.get(name)
            if result is not None:
                rows.append(Row(n, str(item.nfe), result.outcome.label, _TONES[result.outcome],
                                self._detail(result), False))
            elif item == sending:
                rows.append(Row(n, str(item.nfe), "Enviando…", Tone.INFO, "enviando a imagem", True))
            else:
                rows.append(Row(n, str(item.nfe), "Na fila", Tone.NEUTRAL, "aguardando", False))
        return rows

    def _detail(self, result: Result) -> str:
        outcome = result.outcome
        if outcome.moves:
            if result.filed is None:
                return "a foto não pôde ser movida, continua na pasta"
            text = result.filed.relative_to(self._root).as_posix()
            return f"{text} · {result.notice}" if result.notice else text
        if outcome is Outcome.UNKNOWN_STATUS:
            return f"status no portal: {result.detail or 'sem status'}{_STAYS}"
        if outcome is Outcome.NOT_FOUND:
            return f"o portal não encontrou a NF-e{_STAYS}"
        if outcome is Outcome.REFUSED:
            return f"{result.detail or 'o portal recusou a imagem'}{_STAYS}"
        return f"{result.detail or 'o portal não respondeu'}{_STAYS}"
