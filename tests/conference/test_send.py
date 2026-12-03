from datetime import date, datetime

import pytest

from conference.batch import Batch
from conference.photo import Photo, SystemInfo
from conference.send import (
    Group,
    Item,
    Outcome,
    already_sent,
    before_upload,
    date_notice,
    groups,
    portal_date,
    send_day,
    send_items,
)

D13, D14, D15 = date(2026, 11, 13), date(2026, 11, 14), date(2026, 11, 15)


def p(name: str, nfe: int | None = None, typed: date | None = None, confirmed=True, system_date=None, **kw):
    system = SystemInfo("found", system_date, datetime(2026, 11, 25)) if system_date else None
    return Photo(name=name, file_hash=name, nfe=nfe, nfe_source="qr" if nfe else None, typed_date=typed,
                 confirmed=confirmed, system=system, **kw)


class TestGroups:
    def test_ready_photos_grouped_by_date_in_date_order(self):
        batch = Batch([p("a", 1, D15), p("b", 2, D14), p("c", 3, D15), p("d", 4, D13)])
        found, pending = groups(batch)
        assert found == [Group(D13, ("d",)), Group(D14, ("b",)), Group(D15, ("a", "c"))]
        assert pending == 0

    def test_names_keep_the_list_order_inside_a_group(self):
        batch = Batch([p("c", 3, D14), p("A", 1, D14), p("b", 2, D14)])
        assert groups(batch)[0] == [Group(D14, ("A", "b", "c"))]

    def test_the_system_date_decides_the_group(self):
        batch = Batch([p("a", 1, D14, system_date=D15), p("b", 2, D15)])
        assert groups(batch)[0] == [Group(D15, ("a", "b"))]

    def test_photos_that_are_not_ready_are_counted_apart(self):
        batch = Batch([
            p("ready", 1, D14),
            p("to-check", 2, D14, confirmed=False),
            p("no-date", 3, None),
            p("unread", None, None),
            p("dup1", 5, D14, confirmed=False), p("dup2", 5, D14, confirmed=False),
        ])
        found, pending = groups(batch)
        assert found == [Group(D14, ("ready",))]
        assert pending == 5

    def test_discarded_photos_are_neither_sent_nor_pending(self):
        batch = Batch([p("a", 1, D14), p("gone", 2, D14, discarded=True)])
        assert groups(batch) == ([Group(D14, ("a",))], 0)

    def test_nothing_ready(self):
        assert groups(Batch([p("a", 1, D14, confirmed=False)])) == ([], 1)
        assert groups(Batch()) == ([], 0)


def test_the_queue_follows_the_groups_in_date_order():
    batch = Batch([p("a", 1, D15), p("b", 2, D14), p("c", 3, D15)])
    found, _ = groups(batch)
    assert send_items(batch, found) == [Item("b", 2, D14), Item("a", 1, D15), Item("c", 3, D15)]


class TestAlreadySent:
    def test_counts_the_ready_photos_whose_invoice_was_filed(self):
        batch = Batch([p("a", 1, D14), p("b", 2, D14), p("c", 3, D15)])
        assert already_sent(batch, {1: D13, 3: D13, 9: D13}) == 2

    def test_photos_that_are_not_ready_do_not_count(self):
        batch = Batch([p("a", 1, D14, confirmed=False), p("gone", 2, D14, discarded=True)])
        assert already_sent(batch, {1: D13, 2: D13}) == 0

    def test_nothing_filed(self):
        assert already_sent(Batch([p("a", 1, D14)]), {}) == 0


class TestBeforeUpload:
    def test_not_found(self):
        assert before_upload(None, "Não encontrada") is Outcome.NOT_FOUND

    def test_approved_takes_no_image(self):
        assert before_upload("oid", "APROVADO") is Outcome.APPROVED

    @pytest.mark.parametrize("status", ["CANCELADO", "", "pendente"])
    def test_any_other_status_is_unknown(self, status):
        assert before_upload("oid", status) is Outcome.UNKNOWN_STATUS

    def test_pending_goes_on_to_the_upload(self):
        assert before_upload("oid", "PENDENTE") is None


class TestOutcome:
    def test_labels(self):
        assert [o.label for o in Outcome] == [
            "Enviado", "Já aprovada", "Status desconhecido", "Não encontrada", "Recusada", "Falha de conexão",
        ]

    def test_only_sent_and_approved_leave_the_folder(self):
        assert {o for o in Outcome if o.moves} == {Outcome.SENT, Outcome.APPROVED}

    def test_only_failures_are_tried_again(self):
        assert {o for o in Outcome if o.retryable} == {Outcome.REFUSED, Outcome.CONNECTION}


class TestSendDay:
    def test_the_portal_date_at_send_time_wins(self):
        details = {"documentoIndustria": {"dataEntrega": "2026-11-15T12:00:00.000Z"}}
        assert send_day(details, D14) == D15

    def test_without_a_portal_date_the_reviewed_one(self):
        assert send_day({"documentoIndustria": {"dataEntrega": None}}, D14) == D14
        assert send_day({"documentoIndustria": {}}, D14) == D14
        assert send_day({}, D14) == D14

    def test_an_unreadable_portal_date_falls_back_to_the_reviewed_one(self):
        assert send_day({"documentoIndustria": {"dataEntrega": "amanhã"}}, D14) == D14

    def test_notice_only_when_the_portal_date_differs(self):
        assert date_notice(D15, D14) == "data do sistema: 15/11"
        assert date_notice(D14, D14) is None


def test_portal_date_is_noon_utc_as_the_old_flow_sent_it():
    assert portal_date(D14) == "2026-11-14T12:00:00.000Z"
