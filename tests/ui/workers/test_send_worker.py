import threading
from datetime import date

import pytest

import api
from conference.export import ExportFailed
from conference.folders import WorkFolder
from conference.send import Item, Outcome, Result, retry_items
from ui.workers.send import SendWorker

D14, D15 = date(2026, 11, 14), date(2026, 11, 15)
UPLOADED = (True, None)


class FakeApi:
    """Plays scripted results per NF-e for each api call; exceptions are raised."""

    def __init__(self, lookup=None, details=None, upload=None, on_upload=None):
        self._lookup = {n: list(r) for n, r in (lookup or {}).items()}
        self._details = {n: list(r) for n, r in (details or {}).items()}
        self._upload = {n: list(r) for n, r in (upload or {}).items()}
        self._on_upload = on_upload
        self.calls: list[tuple[str, str]] = []
        self.batch_dates: list[str] = []
        self.stops: list = []

    @staticmethod
    def _play(results: list):
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def get_invoice_for_upload(self, session, invoice_num, stop=None):
        self.calls.append(("lookup", invoice_num))
        self.stops.append(stop)
        return self._play(self._lookup[invoice_num])

    def get_invoice_details(self, session, oid, stop=None):
        self.calls.append(("details", oid))
        self.stops.append(stop)
        return self._play(self._details.get(oid, [{"documentoIndustria": {"dataEntrega": None}}]))

    def upload_invoice(self, session, invoice_num, file_path, full_data, batch_date, stop=None):
        self.calls.append(("upload", invoice_num))
        self.batch_dates.append(batch_date)
        self.stops.append(stop)
        if self._on_upload:
            self._on_upload(invoice_num, file_path)
        return self._play(self._upload.get(invoice_num, [UPLOADED]))


def pending(nfe):
    return [(f"oid-{nfe}", "PENDENTE")]


def portal_day(day):
    return [{"documentoIndustria": {"dataEntrega": f"{day.isoformat()}T12:00:00.000Z"}}]


def fake_export(path, folder):
    """The exported image without the pipeline: what was in the photo, as `<stem>.jpg`."""
    target = folder / f"{path.stem}.jpg"
    target.write_bytes(b"exported " + path.read_bytes())
    return target


@pytest.fixture
def work(tmp_path):
    root = tmp_path / "canhotos"
    root.mkdir()
    return WorkFolder(root)


def photos(work, *names):
    for name in names:
        (work.root / name).write_bytes(name.encode())


def item(name, nfe, day=D14):
    return Item(name, nfe, day)


class Run:
    """Runs a worker on the test thread, with every callback landing in `events`."""

    def __init__(self, work, items, fake, *, relogin=lambda: None, export=fake_export, start=False):
        self.events: list = []
        self.results: list[Result] = []
        self.first = threading.Event()
        self.worker = SendWorker(
            session=None,
            work=work,
            items=items,
            relogin=relogin,
            after_fn=lambda _delay, fn, *args: fn(*args),
            on_result=self._result,
            on_done=lambda: self.events.append("done"),
            on_session_lost=lambda: self.events.append("lost"),
            client=fake,
            export=export,
            pause=0,
            on_paused=lambda: self.events.append("paused"),
        )
        if not start:
            self.worker.run()

    def _result(self, result):
        self.results.append(result)
        self.events.append(result.item.nfe)
        self.first.set()

    def outcome(self, nfe) -> Result:
        return next(r for r in self.results if r.item.nfe == nfe)


def in_folder(work, name) -> bool:
    return (work.root / name).is_file()


# results (A2) ---------------------------------------------------------------------

def test_pending_is_sent_and_filed_under_its_date(work):
    photos(work, "a.jpg")
    fake = FakeApi(lookup={"7": pending(7)})

    run = Run(work, [item("a.jpg", 7)], fake)

    result = run.outcome(7)
    assert result.outcome is Outcome.SENT and result.day == D14
    assert result.filed == work.sent_dir / "2026-11-14" / "7.jpg"
    assert result.filed.read_bytes() == b"exported a.jpg"
    assert (work.originals_dir / "2026-11-14" / "7__a.jpg").is_file()
    assert not in_folder(work, "a.jpg")
    assert fake.calls == [("lookup", "7"), ("details", "oid-7"), ("upload", "7")]
    assert run.events == [7, "done"]


def test_approved_takes_no_image_and_is_filed_apart(work):
    photos(work, "a.jpg")
    fake = FakeApi(lookup={"7": [("oid-7", "APROVADO")]})

    run = Run(work, [item("a.jpg", 7)], fake)

    result = run.outcome(7)
    assert result.outcome is Outcome.APPROVED
    assert result.filed == work.approved_dir / "2026-11-14" / "7.jpg"
    assert ("upload", "7") not in fake.calls
    assert not in_folder(work, "a.jpg")


def test_an_unknown_status_sends_nothing_and_stays(work):
    photos(work, "a.jpg")
    fake = FakeApi(lookup={"7": [("oid-7", "CANCELADO")]})

    run = Run(work, [item("a.jpg", 7)], fake)

    assert run.outcome(7) == Result(item("a.jpg", 7), Outcome.UNKNOWN_STATUS, detail="CANCELADO")
    assert fake.calls == [("lookup", "7")]
    assert in_folder(work, "a.jpg")


def test_not_found_stays(work):
    photos(work, "a.jpg")

    run = Run(work, [item("a.jpg", 7)], FakeApi(lookup={"7": [(None, "Não encontrada")]}))

    assert run.outcome(7) == Result(item("a.jpg", 7), Outcome.NOT_FOUND)
    assert in_folder(work, "a.jpg")


def test_refused_by_the_portal_stays_with_its_reason(work):
    photos(work, "a.jpg")
    fake = FakeApi(lookup={"7": pending(7)}, upload={"7": [(False, "Canhoto já possui imagem")]})

    run = Run(work, [item("a.jpg", 7)], fake)

    result = run.outcome(7)
    assert result.outcome is Outcome.REFUSED and result.detail == "Canhoto já possui imagem"
    assert result.filed is None and in_folder(work, "a.jpg")
    assert not work.sent_dir.exists()


def test_a_photo_that_does_not_open_is_refused_without_a_call_to_send(work):
    photos(work, "a.jpg")

    def broken(_path, _folder):
        raise ExportFailed("A foto não abriu.")

    fake = FakeApi(lookup={"7": pending(7)})
    run = Run(work, [item("a.jpg", 7)], fake, export=broken)

    result = run.outcome(7)
    assert result.outcome is Outcome.REFUSED and result.detail == "A foto não abriu."
    assert ("upload", "7") not in fake.calls and in_folder(work, "a.jpg")


@pytest.mark.parametrize("step", ["lookup", "details", "upload"])
def test_a_connection_failure_stays_and_the_send_goes_on(work, step):
    photos(work, "a.jpg", "b.jpg")
    down = api.ConnectionFailed("down")
    fake = FakeApi(
        lookup={"7": [down] if step == "lookup" else pending(7), "8": pending(8)},
        details={"oid-7": [down]} if step == "details" else None,
        upload={"7": [down]} if step == "upload" else None,
    )

    run = Run(work, [item("a.jpg", 7), item("b.jpg", 8)], fake)

    assert run.outcome(7).outcome is Outcome.CONNECTION and in_folder(work, "a.jpg")
    assert run.outcome(8).outcome is Outcome.SENT


def test_an_unexpected_error_is_a_refusal_and_the_send_goes_on(work):
    photos(work, "a.jpg", "b.jpg")
    fake = FakeApi(lookup={"7": [ValueError("bad json")], "8": pending(8)})

    run = Run(work, [item("a.jpg", 7), item("b.jpg", 8)], fake)

    assert run.outcome(7).outcome is Outcome.REFUSED and in_folder(work, "a.jpg")
    assert run.outcome(8).outcome is Outcome.SENT


# dates (A4) -----------------------------------------------------------------------

def test_the_portal_date_at_send_time_decides_the_folder(work):
    photos(work, "a.jpg")
    fake = FakeApi(lookup={"7": pending(7)}, details={"oid-7": portal_day(D15)})

    run = Run(work, [item("a.jpg", 7, D14)], fake)

    result = run.outcome(7)
    assert result.day == D15 and result.notice == "data do sistema: 15/11"
    assert result.filed == work.sent_dir / "2026-11-15" / "7.jpg"


def test_without_a_portal_date_the_reviewed_one_is_sent(work):
    photos(work, "a.jpg")
    fake = FakeApi(lookup={"7": pending(7)})

    run = Run(work, [item("a.jpg", 7, D14)], fake)

    assert fake.batch_dates == ["2026-11-14T12:00:00.000Z"]
    assert run.outcome(7).notice is None


def test_an_approved_invoice_goes_under_the_portal_date(work):
    photos(work, "a.jpg")
    fake = FakeApi(lookup={"7": [("oid-7", "APROVADO")]}, details={"oid-7": portal_day(D15)})

    run = Run(work, [item("a.jpg", 7, D14)], fake)

    assert run.outcome(7).filed == work.approved_dir / "2026-11-15" / "7.jpg"


# folders (A3, R5) -----------------------------------------------------------------

def test_nothing_is_moved_before_the_portal_answers(work):
    photos(work, "a.jpg")
    seen = []
    fake = FakeApi(
        lookup={"7": pending(7)},
        on_upload=lambda _nfe, path: seen.append((in_folder(work, "a.jpg"), work.sent_dir.exists(), path.is_file())),
    )

    Run(work, [item("a.jpg", 7)], fake)

    assert seen == [(True, False, True)]


def test_a_photo_that_cannot_be_moved_is_still_sent(work, monkeypatch):
    photos(work, "a.jpg", "b.jpg")

    def locked(*_args):
        raise PermissionError("open in another program")

    monkeypatch.setattr(WorkFolder, "file_away", locked)
    run = Run(work, [item("a.jpg", 7), item("b.jpg", 8)], FakeApi(lookup={"7": pending(7), "8": pending(8)}))

    result = run.outcome(7)
    assert result.outcome is Outcome.SENT and result.filed is None
    assert in_folder(work, "a.jpg")
    assert run.events == [7, 8, "done"]


def test_the_temporary_images_are_gone_at_the_end(work):
    photos(work, "a.jpg", "b.jpg")
    temps = []

    def export(path, folder):
        temps.append(folder)
        return fake_export(path, folder)

    Run(work, [item("a.jpg", 7), item("b.jpg", 8)], FakeApi(lookup={"7": pending(7), "8": [(None, "x")]}),
        export=export)

    assert temps and not temps[0].exists()
    assert not temps[0].is_relative_to(work.root)


# order (R3) -----------------------------------------------------------------------

def test_one_invoice_at_a_time_in_the_given_order(work):
    photos(work, "a.jpg", "b.jpg", "c.jpg")
    fake = FakeApi(lookup={"9": pending(9), "7": pending(7), "8": pending(8)})

    run = Run(work, [item("c.jpg", 9), item("a.jpg", 7), item("b.jpg", 8, D15)], fake)

    assert [c for c in fake.calls if c[0] == "lookup"] == [("lookup", "9"), ("lookup", "7"), ("lookup", "8")]
    assert run.events == [9, 7, 8, "done"]


def test_the_api_calls_receive_the_stop_event(work):
    photos(work, "a.jpg")
    fake = FakeApi(lookup={"7": pending(7)})

    run = Run(work, [item("a.jpg", 7)], fake)

    assert fake.stops == [run.worker._stop] * 3


# pause and stop (A7, D5) ----------------------------------------------------------

def test_pause_ends_the_current_invoice_and_continue_goes_on_from_there(work):
    photos(work, "a.jpg", "b.jpg", "c.jpg")
    fake = FakeApi(lookup={"7": pending(7), "8": pending(8), "9": pending(9)})
    run = Run(work, [item("a.jpg", 7), item("b.jpg", 8), item("c.jpg", 9)], fake, start=True)
    run.worker.pause()
    run.worker.start()

    run.worker.join(0.3)
    assert run.events == ["paused"] and fake.calls == [] and run.worker.alive

    # Paused as the first result arrives: the next invoice does not start
    run.worker._on_result = lambda result: (run.worker.pause(), run._result(result))
    run.worker.resume()
    assert run.first.wait(2)
    run.worker.join(0.3)
    # The screen hears it once the invoice under way ended: "Pausando…" becomes "Envio pausado"
    assert run.events == ["paused", 7, "paused"] and ("lookup", "8") not in fake.calls

    run.worker._on_result = run._result
    run.worker.resume()
    run.worker.join(2)
    assert run.events == ["paused", 7, "paused", 8, 9, "done"]
    assert [c for c in fake.calls if c[0] == "upload"] == [("upload", "7"), ("upload", "8"), ("upload", "9")]


def test_stop_ends_the_send_and_leaves_the_rest(work):
    photos(work, "a.jpg", "b.jpg")
    fake = FakeApi(lookup={"7": pending(7), "8": pending(8)})
    run = Run(work, [item("a.jpg", 7), item("b.jpg", 8)], fake, start=True)
    run.worker._on_result = lambda result: (run._result(result), run.worker.stop())

    run.worker.run()

    assert run.events == [7, "done"]
    assert ("lookup", "8") not in fake.calls and in_folder(work, "b.jpg")


def test_stop_while_paused_ends_the_send(work):
    photos(work, "a.jpg")
    fake = FakeApi(lookup={"7": pending(7)})
    run = Run(work, [item("a.jpg", 7)], fake, start=True)
    run.worker.pause()
    run.worker.start()
    run.worker.stop()

    run.worker.join(2)
    # "paused" may come first, if the thread reached the wait before the stop
    assert not run.worker.alive and run.events in (["done"], ["paused", "done"]) and fake.calls == []


def test_a_pause_after_a_stop_does_not_hold_the_send(work):
    # "Pausar" clicked while the app closes
    photos(work, "a.jpg")
    run = Run(work, [item("a.jpg", 7)], FakeApi(lookup={"7": pending(7)}), start=True)
    run.worker.stop()
    run.worker.pause()
    run.worker.start()

    run.worker.join(2)
    assert not run.worker.alive and run.events == ["done"]


def test_a_cancel_during_a_retry_wait_ends_the_send(work):
    photos(work, "a.jpg", "b.jpg")
    fake = FakeApi(lookup={"7": [api.Cancelled()], "8": pending(8)})

    run = Run(work, [item("a.jpg", 7), item("b.jpg", 8)], fake)

    assert run.events == ["done"]
    assert in_folder(work, "a.jpg") and in_folder(work, "b.jpg")


def test_an_error_outside_an_invoice_still_ends_the_send(work, monkeypatch):
    # A temp folder that cannot be made (disk full, no permission): the screen must not stay in "Enviando…"
    photos(work, "a.jpg")

    def no_temp(*_args, **_kwargs):
        raise OSError("no space left")

    monkeypatch.setattr("ui.workers.send.tempfile.TemporaryDirectory", no_temp)
    fake = FakeApi(lookup={"7": pending(7)})
    run = Run(work, [item("a.jpg", 7)], fake)

    assert run.events == ["done"] and fake.calls == [] and in_folder(work, "a.jpg")


# session --------------------------------------------------------------------------

def test_an_expired_session_logs_in_again_and_sends(work):
    photos(work, "a.jpg")
    relogins = []
    fake = FakeApi(lookup={"7": pending(7)}, upload={"7": [api.SessionExpired("401"), UPLOADED]})

    run = Run(work, [item("a.jpg", 7)], fake, relogin=lambda: relogins.append(1))

    assert relogins == [1] and run.outcome(7).outcome is Outcome.SENT


def test_a_lost_session_stops_the_send(work):
    photos(work, "a.jpg", "b.jpg")

    def failing_login():
        raise ValueError("E-mail ou senha inválidos.")

    fake = FakeApi(lookup={"7": [api.SessionExpired("401")], "8": pending(8)})
    run = Run(work, [item("a.jpg", 7), item("b.jpg", 8)], fake, relogin=failing_login)

    assert run.events == ["lost"]
    assert fake.calls == [("lookup", "7")]
    assert in_folder(work, "a.jpg") and in_folder(work, "b.jpg")


# try again (A5, D4) ---------------------------------------------------------------

def test_only_failures_are_tried_again():
    results = [
        Result(item("a.jpg", 1), Outcome.SENT),
        Result(item("b.jpg", 2), Outcome.APPROVED),
        Result(item("c.jpg", 3), Outcome.UNKNOWN_STATUS),
        Result(item("d.jpg", 4), Outcome.NOT_FOUND),
        Result(item("e.jpg", 5), Outcome.REFUSED),
        Result(item("f.jpg", 6), Outcome.CONNECTION),
    ]
    assert retry_items(results) == [item("e.jpg", 5), item("f.jpg", 6)]


def test_a_retry_looks_up_first_and_sends_no_second_image(work):
    # The first try timed out after the image may have reached the portal, which then approved it
    photos(work, "a.jpg")
    fake = FakeApi(lookup={"7": [("oid-7", "APROVADO")]})

    run = Run(work, retry_items([Result(item("a.jpg", 7), Outcome.CONNECTION)]), fake)

    assert run.outcome(7).outcome is Outcome.APPROVED
    assert ("upload", "7") not in fake.calls
