import logging
import threading
from datetime import date, datetime

import pytest

import api
from conference.photo import SystemInfo
from ui.workers.portal import PortalWorker

NOW = datetime(2026, 11, 25, 10, 0)
SESSION = object()


def found(day: int) -> SystemInfo:
    return SystemInfo("found", date(2026, 11, day), NOW)


class FakeCheck:
    """Stands in for conference.portal.check: scripted answers per NF-e; an Exception is raised."""

    def __init__(self, answers: dict | None = None):
        self.answers = answers or {}
        self.calls: list[int] = []
        self.stops: list = []

    def __call__(self, session, nfe, relogin, stop=None):
        assert session is SESSION
        self.calls.append(nfe)
        self.stops.append(stop)
        answer = self.answers.get(nfe, SystemInfo("not_found", None, NOW))
        if isinstance(answer, Exception):
            raise answer
        return answer


class Recorder:
    def __init__(self):
        self.results: list[tuple[int, SystemInfo]] = []
        self.session_lost = 0

    def on_result(self, nfe, info):
        self.results.append((nfe, info))

    def on_session_lost(self):
        self.session_lost += 1


def make(check: FakeCheck, recorder: Recorder) -> PortalWorker:
    return PortalWorker(
        SESSION, relogin=lambda: None, after_fn=lambda _delay, fn, *args: fn(*args),
        on_result=recorder.on_result, on_session_lost=recorder.on_session_lost, pause=0, check=check,
    )


def drain(worker: PortalWorker) -> None:
    while worker.process_next():
        pass


class TestQueue:
    def test_checks_one_invoice_at_a_time_in_order(self):
        check, rec = FakeCheck({1: found(20), 2: found(21)}), Recorder()
        worker = make(check, rec)
        worker.enqueue([1, 2, 3])
        drain(worker)
        assert check.calls == [1, 2, 3]
        assert [nfe for nfe, _ in rec.results] == [1, 2, 3]
        assert rec.results[0][1].delivery == date(2026, 11, 20)

    def test_an_invoice_already_waiting_is_not_queued_twice(self):
        check, rec = FakeCheck(), Recorder()
        worker = make(check, rec)
        worker.enqueue([1, 1, 2])
        worker.enqueue([2, 3])
        drain(worker)
        assert check.calls == [1, 2, 3]

    def test_the_open_photo_goes_first(self):
        check, rec = FakeCheck(), Recorder()
        worker = make(check, rec)
        worker.enqueue([1, 2, 3])
        worker.prioritize(3)
        drain(worker)
        assert check.calls == [3, 1, 2]

    def test_prioritizing_an_invoice_not_queued_adds_it_first(self):
        check, rec = FakeCheck(), Recorder()
        worker = make(check, rec)
        worker.enqueue([1, 2])
        worker.prioritize(9)
        drain(worker)
        assert check.calls == [9, 1, 2]

    def test_nothing_queued_means_nothing_to_do(self):
        worker = make(FakeCheck(), Recorder())
        assert worker.process_next() is False


class TestFailures:
    def test_an_unexpected_failure_reports_the_invoice_unavailable_and_goes_on(self, caplog):
        check, rec = FakeCheck({2: RuntimeError("boom"), 3: found(22)}), Recorder()
        worker = make(check, rec)
        worker.enqueue([2, 3])
        with caplog.at_level(logging.ERROR):
            drain(worker)
        assert rec.results[0][0] == 2 and rec.results[0][1].state == "unavailable"
        assert rec.results[1] == (3, found(22))
        assert "NF-e 2 " in caplog.text

    def test_a_lost_session_is_reported_and_stops_the_worker(self):
        check, rec = FakeCheck({1: api.SessionLost()}), Recorder()
        worker = make(check, rec)
        worker.enqueue([1, 2])
        drain(worker)
        assert rec.session_lost == 1
        assert check.calls == [1]
        assert rec.results == []


class TestStop:
    def test_a_stopped_worker_checks_nothing_more(self):
        check, rec = FakeCheck(), Recorder()
        worker = make(check, rec)
        worker.enqueue([1, 2])
        worker.stop()
        assert worker.process_next() is False
        assert check.calls == []

    def test_the_stop_reaches_the_request_and_a_cancelled_check_reports_nothing(self):
        worker_box = {}

        class Cancelling(FakeCheck):
            def __call__(self, session, nfe, relogin, stop=None):
                worker_box["worker"].stop()
                super().__call__(session, nfe, relogin, stop)
                raise api.Cancelled()

        check, rec = Cancelling(), Recorder()
        worker = make(check, rec)
        worker_box["worker"] = worker
        worker.enqueue([1, 2])
        drain(worker)
        assert check.stops[0] is not None and check.stops[0].is_set()
        assert check.calls == [1] and rec.results == [] and rec.session_lost == 0


def test_an_answer_that_arrives_after_stop_is_not_sent_to_the_screen():
    """The screen was left while the request ran: it must not get a result."""
    worker_box = {}

    class StoppedMidway(FakeCheck):
        def __call__(self, session, nfe, relogin, stop=None):
            worker_box["worker"].stop()
            return super().__call__(session, nfe, relogin, stop)

    check, rec = StoppedMidway({1: found(20)}), Recorder()
    worker = make(check, rec)
    worker_box["worker"] = worker
    worker.enqueue([1])
    assert worker.process_next() is False
    assert check.calls == [1] and rec.results == []


@pytest.mark.parametrize("answer", [found(20), api.SessionLost()])
def test_a_callback_queued_before_stop_does_nothing_when_it_runs(answer):
    """The worker queues the callback with after(); the screen may stop it before Tk runs it."""
    queued = []
    check, rec = FakeCheck({1: answer}), Recorder()
    worker = PortalWorker(
        SESSION, relogin=lambda: None, after_fn=lambda _delay, fn, *args: queued.append((fn, args)),
        on_result=rec.on_result, on_session_lost=rec.on_session_lost, pause=0, check=check,
    )
    worker.enqueue([1])
    worker.process_next()
    assert len(queued) == 1
    worker.stop()
    for fn, args in queued:
        fn(*args)
    assert rec.results == [] and rec.session_lost == 0


def test_a_session_lost_after_stop_is_not_sent_to_the_screen():
    worker_box = {}

    class StoppedThenLost(FakeCheck):
        def __call__(self, session, nfe, relogin, stop=None):
            worker_box["worker"].stop()
            super().__call__(session, nfe, relogin, stop)
            raise api.SessionLost()

    check, rec = StoppedThenLost(), Recorder()
    worker = make(check, rec)
    worker_box["worker"] = worker
    worker.enqueue([1])
    assert worker.process_next() is False
    assert rec.session_lost == 0


def test_the_thread_checks_queued_invoices_until_stopped():
    arrived = threading.Event()
    check, rec = FakeCheck({7: found(23)}), Recorder()

    def on_result(nfe, info):
        rec.on_result(nfe, info)
        arrived.set()

    worker = PortalWorker(
        SESSION, relogin=lambda: None, after_fn=lambda _delay, fn, *args: fn(*args),
        on_result=on_result, on_session_lost=rec.on_session_lost, pause=0, check=check,
    )
    worker.start()
    worker.enqueue([7])
    assert arrived.wait(2)
    worker.stop()
    worker.join(2)
    assert not worker.alive
    assert rec.results == [(7, found(23))]
