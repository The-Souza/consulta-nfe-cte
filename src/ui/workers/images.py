import logging
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

import image_pipeline
from image_pipeline.date_area import DateArea, date_area, date_area_in_photo

logger = logging.getLogger(__name__)

_CACHE_SIZE = 30  # prepared photos kept in memory: the open one and its neighbors (plan, "Memória")
# The whole photo is kept at screen size: enough for the panel and for the date box of a photo without QR,
# while 30 camera photos at full size (12 MP) would take over a gigabyte.
_MAX_SIDE = 1600
_FAILED = "Não foi possível preparar esta foto."


def _screen_size(image: np.ndarray) -> np.ndarray:
    if max(image.shape[:2]) <= _MAX_SIDE:
        return image
    scale = _MAX_SIDE / max(image.shape[:2])
    size = (round(image.shape[1] * scale), round(image.shape[0] * scale))
    return cv2.resize(image, size, interpolation=cv2.INTER_AREA)


def _fits(box: tuple[int, int], width: int) -> bool:
    start, end = box
    return 0 <= start < end <= width

Item = tuple[str, Path, tuple[int, int] | None]  # file name, path, saved date box


@dataclass(frozen=True, eq=False)  # its arrays have no single truth value: == would raise
class Prepared:
    """The images the panel shows for a photo (R9, R10). None where the photo has no such image."""

    upright: np.ndarray | None  # the whole photo in the right position
    strip: np.ndarray | None  # straightened from the QR; None without QR
    receipt_area: np.ndarray | None  # date and signature; None without QR
    date: np.ndarray | None  # the date box; None when it was not found (the panel says so)
    date_box: tuple[int, int] | None  # columns of the date box in the receipt area, for the progress file
    error: str | None = None  # why the photo could not be prepared


class ImageWorker:
    """Prepares the images of the photos in the background: the open one first, then its neighbors.

    Only the images of the pipeline are used: the number and the date stay those of the review (#41). A saved
    date box is cut again without the slow label search (R3). The latest photos stay in memory. Each photo
    reaches the screen through `after_fn`; nothing does after stop().
    """

    def __init__(
        self,
        after_fn: Callable,
        on_ready: Callable[[str, Prepared], None],
        process: Callable = image_pipeline.process,
        find_date: Callable[[np.ndarray], DateArea] = date_area,
        find_date_in_photo: Callable[[np.ndarray], DateArea] = date_area_in_photo,
        cache_size: int = _CACHE_SIZE,
    ):
        self._after      = after_fn
        self._on_ready   = on_ready
        self._process    = process
        self._find_date  = find_date
        self._find_date_in_photo = find_date_in_photo
        self._cache_size = cache_size
        self._queue: OrderedDict[str, Item] = OrderedDict()  # name -> item, in the order to prepare
        self._cache: OrderedDict[str, Prepared] = OrderedDict()  # least recently used first
        self._ready = threading.Condition()  # guards the queue, the cache and the generations
        # Bumped by forget(): images read before it, still being prepared or already queued for the screen,
        # are old and never shown.
        self._generations: dict[str, int] = {}
        # The photo being prepared and its generation: reaches the screen when ready, so it is not queued
        # again (#58), unless forget() made what is being read old.
        self._in_flight: tuple[str, int] | None = None
        self._stop = threading.Event()
        # Set by stop(), on the UI thread: a callback queued with after() before it does nothing when it runs.
        self._screen_left = False
        self._thread: threading.Thread | None = None

    def prepare(self, name: str, path: Path, date_box: tuple[int, int] | None = None) -> None:
        """The photo opened on screen: prepared next, or sent at once when it is in memory."""
        with self._ready:
            kept = self._cache.get(name)
            if kept is None and self._being_prepared(name):
                return
            if kept is None:
                self._queue.pop(name, None)
                self._queue[name] = (name, path, date_box)
                self._queue.move_to_end(name, last=False)
                self._ready.notify()
            else:
                self._cache.move_to_end(name)
            generation = self._generations.get(name, 0)
        if kept is not None:
            self._post(name, kept, generation)

    def prefetch(self, items: Iterable[Item]) -> None:
        """The neighbors of the open photo, prepared after it so moving to them is instant."""
        with self._ready:
            for name, path, date_box in items:
                if name not in self._cache and name not in self._queue and not self._being_prepared(name):
                    self._queue[name] = (name, path, date_box)
            self._ready.notify()

    def _being_prepared(self, name: str) -> bool:
        """Called with the lock held."""
        return self._in_flight == (name, self._generations.get(name, 0))

    def focus(self, item: Item, neighbors: Iterable[Item]) -> None:
        """A photo opened on screen and the ones around it: the neighbors queued for a photo left behind
        give way, so moving from this one is instant."""
        with self._ready:
            self._queue.clear()
        self.prepare(*item)
        self.prefetch(neighbors)

    def cached(self, name: str) -> Prepared | None:
        with self._ready:
            return self._cache.get(name)

    def forget(self, name: str) -> None:
        """The file changed: its images are prepared again next time, also if it is being prepared now."""
        with self._ready:
            self._cache.pop(name, None)
            self._generations[name] = self._generations.get(name, 0) + 1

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
        """Prepares the next queued photo. False when there is none or the worker stopped."""
        if self._stop.is_set():
            return False
        with self._ready:
            if not self._queue:
                return False
            _, (name, path, date_box) = self._queue.popitem(last=False)
            generation = self._generations.get(name, 0)
            self._in_flight = (name, generation)
        try:
            prepared = self._prepare(path, date_box)
        except Exception:
            # Handled per photo: the panel says so and the worker goes on with the others.
            logger.exception("Could not prepare the images of %s", name)
            prepared = Prepared(None, None, None, None, None, error=_FAILED)
        if self._stop.is_set():
            return False
        with self._ready:
            self._in_flight = None  # under the same lock as the caching: no gap where it is neither
            if self._generations.get(name, 0) != generation:
                # Its file changed while it was read: these images are old, and the screen asks again.
                return True
            if prepared.error is None:
                self._cache[name] = prepared
                while len(self._cache) > self._cache_size:
                    self._cache.popitem(last=False)
        self._post(name, prepared, generation)
        return True

    def _prepare(self, path: Path, date_box: tuple[int, int] | None) -> Prepared:
        result = self._process(path, use_ocr=False)
        if result.error or result.upright is None:  # the pipeline gives no upright photo without an error
            return Prepared(None, None, None, None, None, error=result.error or _FAILED)
        upright = _screen_size(result.upright)
        area = result.receipt_area
        if area is None:
            # No QR: the labels are looked for in the whole photo. Not saved: the progress keeps receipt-area
            # columns only, so it is looked for again on reopening (rare, 1 to 3 s).
            found = self._find_date_in_photo(upright)
            return Prepared(upright, None, None, found.image if found.anchored else None, None)
        # A box saved by another build may not fit a receipt area of another size: it is looked for again.
        if date_box is None or not _fits(date_box, area.shape[1]):
            found = self._find_date(area)
            if not found.anchored:  # the panel says so (R10) rather than show the whole receipt area
                return Prepared(upright, result.strip, area, None, None)
            return Prepared(upright, result.strip, area, found.image, found.bounds)
        start, end = date_box
        return Prepared(upright, result.strip, area, area[:, start:end], date_box)

    def _post(self, name: str, prepared: Prepared, generation: int) -> None:
        self._after(0, self._deliver, name, prepared, generation)

    def _deliver(self, name: str, prepared: Prepared, generation: int) -> None:
        # Runs on the UI thread, like stop() and forget(): checking here closes the gap between queuing and
        # running.
        if self._screen_left:
            return
        with self._ready:
            current = self._generations.get(name, 0)
        if current == generation:
            self._on_ready(name, prepared)

    def _run(self) -> None:
        while not self._stop.is_set():
            with self._ready:
                while not self._queue and not self._stop.is_set():
                    self._ready.wait()
            self.process_next()
