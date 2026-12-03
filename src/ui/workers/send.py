"""Sends the ready photos to the portal (Etapa 7, R3–R5), one invoice at a time, in the order given.

Each invoice starts with a new lookup, so "Tentar de novo" goes the same way and never sends a second image to a
receipt that left PENDENTE (D4). A photo is only filed after the portal answered (R5). Results reach the screen
through `after_fn`; the screen is the one that changes the review and its progress file.
"""

import logging
import tempfile
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import api
from conference.export import ExportFailed, export_image
from conference.folders import WorkFolder
from conference.send import Outcome, before_upload, date_notice, portal_date, send_day

logger = logging.getLogger(__name__)

# A short breath between invoices, as the old send did, so the portal is not hit in a burst.
_PAUSE = 0.3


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


class SendWorker:
    def __init__(
        self,
        session,
        work: WorkFolder,
        items: list[Item],
        relogin: Callable[[], object],
        after_fn: Callable,
        on_result: Callable[[Result], None],
        on_done: Callable[[], None],
        on_session_lost: Callable[[], None],
        client=api,
        export: Callable[[Path, Path], Path] = export_image,
        pause: float = _PAUSE,
    ):
        self._session         = session
        self._work            = work
        self._items           = list(items)
        self._relogin         = relogin
        self._after           = after_fn
        self._on_result       = on_result
        self._on_done         = on_done
        self._on_session_lost = on_session_lost
        self._api             = client  # the api module; a fake in tests
        self._export          = export
        self._pause           = pause
        # Also given to the requests: a stop cuts the wait between retries short, never an upload under way.
        self._stop = threading.Event()
        self._go = threading.Event()  # cleared by pause(): checked between invoices (R8)
        self._go.set()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self.run, daemon=True)
        self._thread.start()

    def pause(self) -> None:
        """The invoice under way ends; the next one waits for resume()."""
        if not self._stop.is_set():  # a pause after a stop would leave the send waiting forever
            self._go.clear()

    def resume(self) -> None:
        self._go.set()

    def stop(self) -> None:
        """Ends the send when the app closes (D5): after the invoice under way, or at once while it waits to retry
        a request, when nothing was sent yet and that invoice gets no result. What was not sent stays in the
        folder."""
        self._stop.set()
        self._go.set()

    def join(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def run(self) -> None:
        try:
            # The images made for the send live outside the work folder and go away with it
            with tempfile.TemporaryDirectory(prefix="consulta-nfe-", ignore_cleanup_errors=True) as temp:
                self._send_all(Path(temp))
        except api.Cancelled:
            pass
        except api.SessionLost:
            self._after(0, self._on_session_lost)
            return
        except Exception:
            # The temp folder that cannot be made, or anything outside one invoice: the screen must still hear the
            # end, or it stays in "Enviando…"; what was not sent stays in the folder
            logger.exception("The send stopped")
        self._after(0, self._on_done)

    def _send_all(self, temp: Path) -> None:
        for index, item in enumerate(self._items):
            if index:
                self._stop.wait(self._pause)
            self._go.wait()
            if self._stop.is_set():
                return
            self._after(0, self._on_result, self._send_one(item, temp))

    def _send_one(self, item: Item, temp: Path) -> Result:
        """The result of one invoice. Cancel and session loss propagate and stop the send."""
        try:
            return self._send(item, temp)
        except (api.Cancelled, api.SessionLost):
            raise
        except api.ConnectionFailed:
            return Result(item, Outcome.CONNECTION)
        except ExportFailed as error:
            return Result(item, Outcome.REFUSED, detail=str(error))
        except Exception as error:
            logger.exception("Could not send NF-e %s", item.nfe)
            return Result(item, Outcome.REFUSED, detail=api.friendly_error(error))

    def _send(self, item: Item, temp: Path) -> Result:
        nfe = str(item.nfe)
        oid, status = self._call(lambda: self._api.get_invoice_for_upload(self._session, nfe, stop=self._stop))
        outcome = before_upload(oid, status)
        if outcome is Outcome.NOT_FOUND:
            return Result(item, outcome)
        if outcome is Outcome.UNKNOWN_STATUS:
            logger.info("NF-e %s has status %r in the portal: not sent", nfe, status)
            return Result(item, outcome, detail=status)

        image = self._export(self._work.inputs_dir / item.name, temp)
        details = self._call(lambda: self._api.get_invoice_details(self._session, oid, stop=self._stop))
        day = send_day(details, item.day)
        if outcome is None:  # PENDENTE: the image goes
            ok, error = self._call(lambda: self._api.upload_invoice(
                self._session, nfe, image, details, portal_date(day), stop=self._stop,
            ))
            if not ok:
                return Result(item, Outcome.REFUSED, day=day, detail=error)
            outcome = Outcome.SENT
        return Result(item, outcome, day=day, notice=date_notice(day, item.day), filed=self._file(outcome, day, item, image))

    def _file(self, outcome: Outcome, day: date, item: Item, image: Path) -> Path | None:
        # The portal already answered: a photo that cannot be moved does not undo the send (R5)
        try:
            return self._work.file_away(outcome, day, item.nfe, image, item.name)
        except OSError:
            logger.exception("NF-e %s: %s could not be filed", item.nfe, item.name)
            return None

    def _call(self, fn: Callable):
        return api.call_with_relogin(fn, self._relogin)
