import logging
import threading
from collections.abc import Callable, Iterable
from datetime import datetime

import api
from conference import portal
from conference.photo import SystemInfo

logger = logging.getLogger(__name__)

# A short breath between invoices, as the send step does, so the portal is not hit in a burst.
_PAUSE = 0.3


class PortalWorker:
    """Looks the invoices of the review up in the portal in the background, one at a time (R14).

    Invoices are queued without repeats; the one of the photo on screen goes first. Each answer reaches the
    screen through `after_fn`. It runs until stop(): a lost session stops it too, after telling the screen.
    """

    def __init__(
        self,
        session,
        relogin: Callable[[], object],
        after_fn: Callable,
        on_result: Callable[[int, SystemInfo], None],
        on_session_lost: Callable[[], None],
        pause: float = _PAUSE,
        check: Callable[..., SystemInfo] = portal.check,
    ):
        self._session         = session
        self._relogin         = relogin
        self._after           = after_fn
        self._on_result       = on_result
        self._on_session_lost = on_session_lost
        self._pause           = pause
        self._check           = check
        self._queue: list[int] = []
        self._ready = threading.Condition()
        # Also given to the requests: a stop cuts the wait between retries short (not a request in flight).
        self._stop = threading.Event()
        # Set by stop(), on the UI thread: a callback queued with after() before it does nothing when it runs.
        self._screen_left = False
        self._thread: threading.Thread | None = None

    def enqueue(self, nfes: Iterable[int]) -> None:
        with self._ready:
            for nfe in nfes:
                if nfe not in self._queue:
                    self._queue.append(nfe)
            self._ready.notify()

    def prioritize(self, nfe: int) -> None:
        """The photo opened on screen: its invoice is the next one checked."""
        with self._ready:
            if nfe in self._queue:
                self._queue.remove(nfe)
            self._queue.insert(0, nfe)
            self._ready.notify()

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Called by the screen when it leaves: nothing reaches it afterwards, not even a queued callback."""
        self._screen_left = True
        self._stop.set()
        with self._ready:
            self._ready.notify_all()

    def join(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def process_next(self) -> bool:
        """Checks the next queued invoice. False when there is none or the worker stopped."""
        if self._stop.is_set():
            return False
        with self._ready:
            if not self._queue:
                return False
            nfe = self._queue.pop(0)
        try:
            info = self._check(self._session, nfe, self._relogin, stop=self._stop)
        except api.Cancelled:
            return False
        except api.SessionLost:
            if not self._stop.is_set():  # nothing reaches a screen that already stopped the worker
                self._stop.set()
                self._post(self._on_session_lost)
            return False
        except Exception:
            # Handled per invoice: the screen lets the date be typed and the worker goes on.
            logger.exception("Could not check NF-e %s in the portal", nfe)
            info = SystemInfo("unavailable", None, datetime.now())
        if self._stop.is_set():
            return False  # stopped while the request ran: the screen that asked is gone
        self._post(self._on_result, nfe, info)
        return True

    def _post(self, callback: Callable, *args) -> None:
        self._after(0, self._deliver, callback, args)

    def _deliver(self, callback: Callable, args: tuple) -> None:
        # Runs on the UI thread, like stop(): checking here closes the gap between queuing and running.
        if not self._screen_left:
            callback(*args)

    def _run(self) -> None:
        while not self._stop.is_set():
            with self._ready:
                while not self._queue and not self._stop.is_set():
                    self._ready.wait()
            if self.process_next():
                self._stop.wait(self._pause)
