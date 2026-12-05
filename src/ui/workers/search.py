import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable, TypeVar

import api
import drivers
from drivers import CteLookup, DriverLookup
from utils.search_results import cte_invoices, missing_cte_rows
from utils.status import CONNECTION_FAILED

logger = logging.getLogger(__name__)

T = TypeVar("T")

BRAKE_AFTER = 3      # connection failures in a row before pausing
BRAKE_SECONDS = 10
PACE_SECONDS = 0.05  # gap between invoices, to not hammer the server
CANCEL_POLL_SECONDS = 0.1  # how often a Supabase read checks Cancelar


@dataclass
class SearchCallbacks:
    on_row: Callable[[dict, float, int, int, float], None]  # row, progress, current, total, elapsed
    on_notice: Callable[[str], None]
    on_done: Callable[[list[int]], None]  # invoices that still failed by connection
    on_cancel: Callable[[], None]
    on_session_lost: Callable[[], None]
    on_drivers: Callable[[DriverLookup], None]  # before the first invoice, and again if the CT-e found more
    # Search by CT-e, before the first invoice: the invoices to query and the rows of CT-es without invoices
    on_ctes: Callable[[list[int], list[dict]], None] = lambda invoices, missing: None
    # Search by CT-e without the sheet ("off" or "failed"): the search stops before the portal
    on_unavailable: Callable[[str], None] = lambda state: None


class SearchWorker:
    """Queries invoices one by one, pausing when the server looks unstable and retrying connection
    failures once at the end. All callbacks go through after_fn, so the UI is only touched on the
    main thread."""

    def __init__(
        self,
        session,
        invoices: list[int],
        stop_event: threading.Event,
        after_fn: Callable,
        callbacks: SearchCallbacks,
        relogin: Callable[[], object] | None,
        get_invoice: Callable = api.get_invoice,
        warm_up: Callable = api.warm_up,
        wait: Callable[[float], None] | None = None,
        pace: float = PACE_SECONDS,
        drivers: DriverLookup | None = None,  # already read: a retry doesn't read Supabase again
        get_drivers: Callable[[list[int]], DriverLookup] = drivers.get_drivers,
        get_drivers_by_cte: Callable[[set[int]], DriverLookup] = drivers.get_drivers_by_cte,
        ctes: list[int] | None = None,  # search by CT-e: the invoices come from the sheet
        get_invoices_by_cte: Callable[[list[int]], CteLookup] = drivers.get_invoices_by_cte,
    ):
        self._session     = session
        self._invoices    = invoices
        self._stop        = stop_event
        self._after       = after_fn
        self._cb          = callbacks
        self._relogin     = relogin
        self._get_invoice = get_invoice
        self._warm_up     = warm_up
        self._wait        = wait or (lambda seconds: api._wait(seconds, stop_event))
        self._pace        = pace
        self._drivers     = drivers
        self._get_drivers = get_drivers
        self._get_drivers_by_cte = get_drivers_by_cte
        self._ctes        = ctes
        self._get_invoices_by_cte = get_invoices_by_cte
        self._rows: dict[int, dict] = {}  # latest row of each invoice of this run
        self._t0          = 0.0

    def run(self) -> None:
        self._t0 = time.time()  # the time shown counts the sheet reads too, not only the portal
        try:
            if self._ctes is not None and not self._resolve_ctes(self._ctes):
                return
            failures = self._search()
        except api.Cancelled:
            self._after(0, self._cb.on_cancel)
        except api.SessionLost:
            self._after(0, self._cb.on_session_lost)
        else:
            self._after(0, self._cb.on_done, failures)

    def _resolve_ctes(self, ctes: list[int]) -> bool:
        """Reads the invoices of each CT-e from the sheet; without the sheet, reports why and stops."""
        lookup = self._cancellable(lambda: self._get_invoices_by_cte(ctes), CteLookup({}, None, "failed"))
        if lookup.state != "ok":
            self._after(0, self._cb.on_unavailable, lookup.state)
            return False
        self._invoices = cte_invoices(ctes, lookup.invoices)
        deliveries = {nfe: d for invoices in lookup.invoices.values() for nfe, d in invoices.items()}
        self._drivers = DriverLookup(deliveries, lookup.updated_at, "ok")
        self._after(0, self._cb.on_drivers, self._drivers)
        missing = missing_cte_rows(ctes, lookup.invoices, lookup.without_invoices)
        self._after(0, self._cb.on_ctes, list(self._invoices), missing)
        return True

    def _search(self) -> list[int]:
        if not self._invoices:
            return []
        if self._drivers is None or self._drivers.state == "failed":  # a retry may find Supabase back
            self._drivers = self._cancellable(
                lambda: self._get_drivers(self._invoices), DriverLookup({}, None, "failed"),
            )
            self._after(0, self._cb.on_drivers, self._drivers)
        try:
            self._warm_up(self._session, self._invoices[0])
        except Exception:
            logger.debug("Warm-up failed", exc_info=True)

        failures = self._pass(self._invoices)
        if failures:
            self._after(0, self._cb.on_notice, f"Tentando de novo {len(failures)} NF-e(s) com falha de conexão…")
            failures = self._pass(failures)
        self._fill_drivers_by_cte()
        return failures

    def _fill_drivers_by_cte(self) -> None:
        """A load issued with a single XML has no invoices in the sheet, only its CT-e: rows still without
        a driver get the driver and date of their CT-e."""
        if self._drivers is None or self._drivers.state != "ok":
            return
        pending = [r for r in self._rows.values() if not r["Motorista"] and r["CT-e"].isdigit()]
        if not pending:
            return
        if self._stop.is_set():
            raise api.Cancelled()
        ctes = {int(r["CT-e"]) for r in pending}
        by_cte = self._cancellable(
            lambda: self._get_drivers_by_cte(ctes), DriverLookup({}, None, "failed"),
        ).deliveries
        found: dict = {}
        total = len(self._invoices)
        for row in pending:
            delivery = by_cte.get(int(row["CT-e"]))
            if delivery is None:
                continue
            found[row["NF-e"]] = delivery
            updated = {**row, "Motorista": delivery.driver, "Entrega": delivery.date}
            self._after(0, self._cb.on_row, updated, 1.0, total, total, time.time() - self._t0)
        if found:
            self._drivers = DriverLookup(
                {**self._drivers.deliveries, **found}, self._drivers.updated_at, self._drivers.state,
            )
            self._after(0, self._cb.on_drivers, self._drivers)

    def _cancellable(self, read: Callable[[], T], failed: T) -> T:
        """Runs a Supabase read on its own thread so Cancelar answers at once, even while a request
        waits for its timeout. A cancelled read is abandoned; its result is ignored. An unexpected
        error gives `failed`."""
        result: list[T] = []

        def target() -> None:
            try:
                result.append(read())
            except Exception:  # never leave the search without an answer
                logger.warning("Unexpected error reading the sheet", exc_info=True)
                result.append(failed)

        thread = threading.Thread(target=target, daemon=True)
        thread.start()
        while True:
            thread.join(CANCEL_POLL_SECONDS)
            if not thread.is_alive():
                return result[0]
            if self._stop.is_set():
                raise api.Cancelled()

    def _pass(self, invoices: list[int]) -> list[int]:
        failures: list[int] = []
        streak = 0
        total = len(invoices)
        for i, invoice_num in enumerate(invoices):
            if self._stop.is_set():
                raise api.Cancelled()

            row, connection_failed = self._query(invoice_num)
            self._rows[invoice_num] = row
            self._after(0, self._cb.on_row, row, (i + 1) / total, i + 1, total, time.time() - self._t0)

            if connection_failed:
                failures.append(invoice_num)
                streak += 1
                if streak >= BRAKE_AFTER:
                    self._after(0, self._cb.on_notice, "Servidor instável, aguardando…")
                    self._wait(BRAKE_SECONDS)
                    streak = 0
            else:
                streak = 0
            if self._pace:
                time.sleep(self._pace)
        return failures

    def _query(self, invoice_num: int) -> tuple[dict, bool]:
        """Row for one invoice and whether it failed by connection. Cancel and session loss propagate."""
        try:
            cte, status, has_image = api.call_with_relogin(
                lambda: self._get_invoice(self._session, invoice_num, stop=self._stop), self._relogin,
            )
            connection_failed = False
        except (api.Cancelled, api.SessionLost):
            raise
        except api.ConnectionFailed:
            cte, status, has_image, connection_failed = "-", CONNECTION_FAILED, "-", True
        except Exception as e:
            cte, status, has_image, connection_failed = "-", api.friendly_error(e), "-", False
        delivery = self._drivers.deliveries.get(invoice_num) if self._drivers else None
        row = {
            "NF-e": invoice_num, "CT-e": cte, "Imagem": has_image, "Status": status,
            "Motorista": delivery.driver if delivery else "",
            "Entrega": delivery.date if delivery else None,
        }
        return row, connection_failed
