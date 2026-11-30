import logging
import threading
from pathlib import Path

import numpy as np
import pytest

from image_pipeline import CanhotoResult
from image_pipeline.date_area import DateArea
from ui.workers.images import ImageWorker

UPRIGHT = np.zeros((40, 60, 3), np.uint8)
STRIP = np.ones((20, 60, 3), np.uint8)
AREA = np.arange(10 * 50 * 3, dtype=np.uint8).reshape(10, 50, 3)


class FakePipeline:
    """process() and date_area() scripted per file name; an Exception is raised."""

    def __init__(self, results: dict | None = None, boxes: dict | None = None, photo_boxes: dict | None = None):
        self.results = results or {}
        self.boxes = boxes or {}
        self.photo_boxes = photo_boxes or {}  # name -> (y0, y1, x0, x1) in the whole photo, or None
        self.processed: list[tuple[str, bool]] = []
        self.dated: list[str] = []
        self.dated_in_photo: list[str] = []
        self._current = None

    def process(self, path, use_ocr=True):
        name = Path(path).name
        self.processed.append((name, use_ocr))
        self._current = name
        result = self.results.get(name, CanhotoResult(Path(path), nfe=1, upright=UPRIGHT, strip=STRIP,
                                                      receipt_area=AREA))
        if isinstance(result, Exception):
            raise result
        return result

    def date_area(self, area):
        self.dated.append(self._current)
        box = self.boxes.get(self._current, (10, 30))
        if box is None:
            return DateArea(area, anchored=False)
        return DateArea(area[:, box[0]:box[1]], anchored=True, bounds=box)

    def date_area_in_photo(self, photo):
        self.dated_in_photo.append(self._current)
        box = self.photo_boxes.get(self._current)
        if box is None:
            return DateArea(photo, anchored=False)
        y0, y1, x0, x1 = box
        return DateArea(photo[y0:y1, x0:x1], anchored=True)


class Recorder:
    def __init__(self):
        self.ready: list[tuple[str, object]] = []

    def __call__(self, name, prepared):
        self.ready.append((name, prepared))

    @property
    def names(self):
        return [name for name, _ in self.ready]


def make(fake: FakePipeline, rec: Recorder, cache_size: int = 30, after=None) -> ImageWorker:
    return ImageWorker(
        after_fn=after or (lambda _delay, fn, *args: fn(*args)), on_ready=rec,
        process=fake.process, find_date=fake.date_area, find_date_in_photo=fake.date_area_in_photo,
        cache_size=cache_size,
    )


def drain(worker: ImageWorker) -> None:
    while worker.process_next():
        pass


def item(name: str, box=None) -> tuple[str, Path, tuple[int, int] | None]:
    return name, Path("entrada") / name, box


class TestOrder:
    def test_neighbors_are_prepared_in_order_after_the_open_photo(self):
        fake, rec = FakePipeline(), Recorder()
        worker = make(fake, rec)
        worker.prefetch([item("b.jpg"), item("c.jpg")])
        worker.prepare(*item("a.jpg"))
        drain(worker)
        assert rec.names == ["a.jpg", "b.jpg", "c.jpg"]

    def test_a_photo_already_waiting_is_not_queued_twice(self):
        fake, rec = FakePipeline(), Recorder()
        worker = make(fake, rec)
        worker.prefetch([item("a.jpg"), item("b.jpg"), item("a.jpg")])
        drain(worker)
        assert rec.names == ["a.jpg", "b.jpg"]

    def test_focus_puts_the_open_photo_first_and_replaces_the_old_neighbors(self):
        """Jumping to another photo: the neighbors of the one left behind are no longer worth preparing."""
        fake, rec = FakePipeline(), Recorder()
        worker = make(fake, rec)
        worker.focus(item("a.jpg"), [item("b.jpg"), item("c.jpg")])
        worker.focus(item("x.jpg"), [item("y.jpg"), item("b.jpg")])
        drain(worker)
        assert rec.names == ["x.jpg", "y.jpg", "b.jpg"]

    def test_focus_on_a_kept_photo_sends_it_at_once_and_queues_its_neighbors(self):
        fake, rec = FakePipeline(), Recorder()
        worker = make(fake, rec)
        worker.prepare(*item("a.jpg"))
        drain(worker)
        worker.focus(item("a.jpg"), [item("b.jpg")])
        drain(worker)
        assert rec.names == ["a.jpg", "a.jpg", "b.jpg"]
        assert [name for name, _ in fake.processed] == ["a.jpg", "b.jpg"]

    def test_a_photo_being_prepared_is_not_queued_again(self):
        """Pressing ↓ onto the neighbor being prefetched: it is shown when ready, not prepared twice (#58)."""
        box = {}

        class StepMidway(FakePipeline):
            def process(self, path, use_ocr=True):
                if Path(path).name == "b.jpg" and not box.get("stepped"):
                    box["stepped"] = True
                    box["worker"].focus(item("b.jpg"), [item("a.jpg"), item("c.jpg")])
                    box["worker"].prepare(*item("b.jpg"))
                    box["worker"].prefetch([item("b.jpg")])
                return super().process(path, use_ocr)

        fake, rec = StepMidway(), Recorder()
        worker = make(fake, rec)
        box["worker"] = worker
        worker.focus(item("a.jpg"), [item("b.jpg"), item("c.jpg")])
        drain(worker)
        assert [name for name, _ in fake.processed] == ["a.jpg", "b.jpg", "c.jpg"]
        assert rec.names == ["a.jpg", "b.jpg", "c.jpg"]

    def test_a_photo_forgotten_while_being_prepared_is_queued_again(self):
        """Its file changed meanwhile: the images being read are old, so it must be read again."""
        box = {}

        class ChangedMidway(FakePipeline):
            def process(self, path, use_ocr=True):
                if not box.get("changed"):
                    box["changed"] = True
                    box["worker"].forget("a.jpg")
                    box["worker"].prepare(*item("a.jpg"))
                return super().process(path, use_ocr)

        fake, rec = ChangedMidway(), Recorder()
        worker = make(fake, rec)
        box["worker"] = worker
        worker.prepare(*item("a.jpg"))
        drain(worker)
        assert [name for name, _ in fake.processed] == ["a.jpg", "a.jpg"]
        assert rec.names == ["a.jpg"]

    def test_the_photo_is_read_again_without_ocr(self):
        """Only the images are used: the number and the date stay those of the review (#41)."""
        fake, rec = FakePipeline(), Recorder()
        worker = make(fake, rec)
        worker.prepare(*item("a.jpg"))
        drain(worker)
        assert fake.processed == [("a.jpg", False)]


class TestImages:
    def test_a_photo_with_qr_gets_its_strip_receipt_area_and_date_box(self):
        fake, rec = FakePipeline(boxes={"a.jpg": (10, 30)}), Recorder()
        worker = make(fake, rec)
        worker.prepare(*item("a.jpg"))
        drain(worker)
        prepared = rec.ready[0][1]
        assert prepared.upright is UPRIGHT and prepared.strip is STRIP and prepared.receipt_area is AREA
        assert np.array_equal(prepared.date, AREA[:, 10:30])
        assert prepared.date_box == (10, 30) and prepared.error is None

    def test_a_saved_date_box_is_cut_again_without_looking_for_it(self):
        fake, rec = FakePipeline(), Recorder()
        worker = make(fake, rec)
        worker.prepare(*item("a.jpg", box=(5, 25)))
        drain(worker)
        prepared = rec.ready[0][1]
        assert fake.dated == []
        assert np.array_equal(prepared.date, AREA[:, 5:25]) and prepared.date_box == (5, 25)

    def test_a_date_box_not_found_gives_no_date_image(self):
        """The panel says the date could not be found (R10), instead of the whole receipt area."""
        fake, rec = FakePipeline(boxes={"a.jpg": None}), Recorder()
        worker = make(fake, rec)
        worker.prepare(*item("a.jpg"))
        drain(worker)
        prepared = rec.ready[0][1]
        assert prepared.date is None and prepared.date_box is None
        assert prepared.receipt_area is AREA and prepared.strip is STRIP

    @pytest.mark.parametrize("box", [(40, 80), (30, 10), (-5, 20)])
    def test_a_saved_date_box_that_no_longer_fits_is_looked_for_again(self, box):
        """Boxes saved by another build may not fit a receipt area of another size."""
        fake, rec = FakePipeline(boxes={"a.jpg": (10, 30)}), Recorder()
        worker = make(fake, rec)
        worker.prepare(*item("a.jpg", box=box))
        drain(worker)
        prepared = rec.ready[0][1]
        assert fake.dated == ["a.jpg"]
        assert prepared.date_box == (10, 30) and prepared.date.shape[1] == 20

    def test_a_large_photo_is_kept_at_screen_size(self):
        """30 camera photos at full size would take over a gigabyte of memory."""
        big = np.zeros((3000, 4000, 3), np.uint8)
        fake = FakePipeline({"a.jpg": CanhotoResult(Path("a.jpg"), upright=big)})
        rec = Recorder()
        worker = make(fake, rec)
        worker.prepare(*item("a.jpg"))
        drain(worker)
        assert rec.ready[0][1].upright.shape == (1200, 1600, 3)

    def test_a_photo_already_at_screen_size_is_kept_as_is(self):
        fake, rec = FakePipeline(), Recorder()
        worker = make(fake, rec)
        worker.prepare(*item("a.jpg"))
        drain(worker)
        assert rec.ready[0][1].upright is UPRIGHT

    def test_a_photo_without_qr_has_its_date_box_looked_for_in_the_whole_photo(self):
        """Not saved in the progress: only receipt-area columns are, so it is looked for again on reopening."""
        fake = FakePipeline({"a.jpg": CanhotoResult(Path("a.jpg"), upright=UPRIGHT)}, photo_boxes={"a.jpg": (5, 25, 10, 50)})
        rec = Recorder()
        worker = make(fake, rec)
        worker.prepare(*item("a.jpg"))
        drain(worker)
        prepared = rec.ready[0][1]
        assert prepared.upright is UPRIGHT
        assert prepared.strip is None and prepared.receipt_area is None
        assert np.array_equal(prepared.date, UPRIGHT[5:25, 10:50]) and prepared.date_box is None
        assert fake.dated == [] and fake.dated_in_photo == ["a.jpg"]

    def test_a_photo_without_qr_and_no_date_box_found_has_only_the_whole_photo(self):
        fake = FakePipeline({"a.jpg": CanhotoResult(Path("a.jpg"), upright=UPRIGHT)})
        rec = Recorder()
        worker = make(fake, rec)
        worker.prepare(*item("a.jpg"))
        drain(worker)
        prepared = rec.ready[0][1]
        assert prepared.upright is UPRIGHT and prepared.date is None and prepared.date_box is None


class TestFailures:
    def test_a_photo_that_does_not_open_says_why(self):
        fake = FakePipeline({"a.jpg": CanhotoResult(Path("a.jpg"), error="O arquivo não é uma imagem.")})
        rec = Recorder()
        worker = make(fake, rec)
        worker.prepare(*item("a.jpg"))
        drain(worker)
        prepared = rec.ready[0][1]
        assert prepared.error == "O arquivo não é uma imagem." and prepared.upright is None

    def test_a_photo_that_breaks_the_pipeline_is_reported_and_the_rest_is_prepared(self, caplog):
        fake, rec = FakePipeline({"a.jpg": RuntimeError("boom")}), Recorder()
        worker = make(fake, rec)
        worker.prefetch([item("a.jpg"), item("b.jpg")])
        with caplog.at_level(logging.ERROR):
            drain(worker)
        assert rec.names == ["a.jpg", "b.jpg"]
        assert rec.ready[0][1].error and rec.ready[1][1].error is None
        assert "a.jpg" in caplog.text


class TestCache:
    def test_a_prepared_photo_is_kept_in_memory(self):
        fake, rec = FakePipeline(), Recorder()
        worker = make(fake, rec)
        worker.prepare(*item("a.jpg"))
        drain(worker)
        assert worker.cached("a.jpg") is rec.ready[0][1]
        assert worker.cached("b.jpg") is None

    def test_opening_a_kept_photo_again_does_not_read_it_again(self):
        fake, rec = FakePipeline(), Recorder()
        worker = make(fake, rec)
        worker.prepare(*item("a.jpg"))
        drain(worker)
        worker.prepare(*item("a.jpg"))
        worker.prefetch([item("a.jpg")])
        drain(worker)
        assert fake.processed == [("a.jpg", False)]
        assert rec.names == ["a.jpg", "a.jpg"]

    def test_only_the_latest_photos_are_kept(self):
        fake, rec = FakePipeline(), Recorder()
        worker = make(fake, rec, cache_size=2)
        worker.prefetch([item("a.jpg"), item("b.jpg"), item("c.jpg")])
        drain(worker)
        assert worker.cached("a.jpg") is None
        assert worker.cached("b.jpg") is not None and worker.cached("c.jpg") is not None

    def test_a_photo_forgotten_while_it_is_prepared_is_neither_kept_nor_shown(self):
        """Its file changed meanwhile: the old images must not show; the screen asks for it again."""
        box = {}

        class ChangedMidway(FakePipeline):
            def process(self, path, use_ocr=True):
                result = super().process(path, use_ocr)
                box["worker"].forget(Path(path).name)
                return result

        fake, rec = ChangedMidway(), Recorder()
        worker = make(fake, rec)
        box["worker"] = worker
        worker.prepare(*item("a.jpg"))
        drain(worker)
        assert worker.cached("a.jpg") is None and rec.ready == []

    def test_a_photo_forgotten_after_it_was_queued_for_the_screen_is_not_shown(self):
        """forget() runs on the UI thread between after() and the callback: the old images must not show."""
        queued = []
        fake, rec = FakePipeline(), Recorder()
        worker = make(fake, rec, after=lambda _delay, fn, *args: queued.append((fn, args)))
        worker.prepare(*item("a.jpg"))
        worker.process_next()
        worker.forget("a.jpg")
        for fn, args in queued:
            fn(*args)
        assert rec.ready == [] and worker.cached("a.jpg") is None

    def test_a_photo_prepared_again_after_forget_is_shown(self):
        fake, rec = FakePipeline(), Recorder()
        worker = make(fake, rec)
        worker.prepare(*item("a.jpg"))
        drain(worker)
        worker.forget("a.jpg")
        worker.prepare(*item("a.jpg"))
        drain(worker)
        assert rec.names == ["a.jpg", "a.jpg"] and len(fake.processed) == 2

    def test_forget_drops_a_photo_whose_file_changed(self):
        fake, rec = FakePipeline(), Recorder()
        worker = make(fake, rec)
        worker.prepare(*item("a.jpg"))
        drain(worker)
        worker.forget("a.jpg")
        assert worker.cached("a.jpg") is None


class TestStop:
    def test_a_stopped_worker_prepares_nothing_more(self):
        fake, rec = FakePipeline(), Recorder()
        worker = make(fake, rec)
        worker.prefetch([item("a.jpg")])
        worker.stop()
        assert worker.process_next() is False
        assert fake.processed == [] and rec.ready == []

    @pytest.mark.parametrize("cached", [False, True])
    def test_a_callback_queued_before_stop_does_nothing_when_it_runs(self, cached):
        queued = []
        fake, rec = FakePipeline(), Recorder()
        worker = make(fake, rec, after=lambda _delay, fn, *args: queued.append((fn, args)))
        if cached:
            worker.prepare(*item("a.jpg"))
            worker.process_next()
            queued.clear()
        worker.prepare(*item("a.jpg"))
        worker.process_next()
        assert len(queued) == 1
        worker.stop()
        for fn, args in queued:
            fn(*args)
        assert rec.ready == []


def test_the_thread_prepares_queued_photos_until_stopped():
    arrived = threading.Event()
    fake, rec = FakePipeline(), Recorder()

    def on_ready(name, prepared):
        rec(name, prepared)
        arrived.set()

    worker = ImageWorker(after_fn=lambda _delay, fn, *args: fn(*args), on_ready=on_ready,
                         process=fake.process, find_date=fake.date_area)
    worker.start()
    worker.prepare(*item("a.jpg"))
    assert arrived.wait(2)
    worker.stop()
    worker.join(2)
    assert not worker.alive
    assert rec.names == ["a.jpg"]
