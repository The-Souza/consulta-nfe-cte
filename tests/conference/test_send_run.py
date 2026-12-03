from datetime import date
from pathlib import Path

import pytest

from conference.send import Group, Item, Outcome, Result
from conference.send_run import Card, Phase, Row, SendRun
from utils.status import Tone

D14, D15 = date(2026, 11, 14), date(2026, 11, 15)
ROOT = Path("C:/canhotos")
A, B, C = Item("a.jpg", 7, D14), Item("b.jpg", 8, D14), Item("c.jpg", 9, D15)


def run() -> SendRun:
    return SendRun([Group(D14, ("a.jpg", "b.jpg")), Group(D15, ("c.jpg",))], [A, B, C], ROOT)


def sent(item, day=None, notice=None, folder="enviados"):
    day = day or item.day
    return Result(item, Outcome.SENT, day=day, notice=notice,
                  filed=ROOT / folder / day.isoformat() / f"{item.nfe}.jpg")


class TestProgress:
    def test_nothing_answered_yet(self):
        send = run()
        assert (send.dates, send.finished, send.total, send.totals()) == (2, 0, 3, (0, 0, 0))
        assert send.current == A and send.current_group == 0

    def test_each_answer_moves_the_queue(self):
        send = run()
        send.record(sent(A))
        send.record(Result(B, Outcome.APPROVED, day=D14, filed=ROOT / "ja-aprovadas" / "2026-11-14" / "8.jpg"))
        assert send.current == C and send.current_group == 1
        send.record(Result(C, Outcome.CONNECTION))
        assert send.current is None and send.finished == 3
        assert send.totals() == (1, 1, 1)

    def test_everything_that_stayed_counts_as_a_failure(self):
        send = run()
        send.record(Result(A, Outcome.NOT_FOUND))
        send.record(Result(B, Outcome.UNKNOWN_STATUS, detail="CANCELADO"))
        send.record(Result(C, Outcome.REFUSED, detail="x"))
        assert send.totals() == (0, 0, 3)
        assert send.failed_nfes() == [7, 8, 9]


class TestRetry:
    def test_only_refused_and_connection_go_again_and_wait_in_the_queue(self):
        send = run()
        send.record(Result(A, Outcome.NOT_FOUND))
        send.record(Result(B, Outcome.CONNECTION))
        send.record(Result(C, Outcome.REFUSED, detail="x"))
        assert send.can_retry
        assert send.retry() == [B, C]
        assert send.finished == 1 and send.current == B and send.total == 3
        assert send.totals() == (0, 0, 1)

    def test_nothing_to_retry(self):
        send = run()
        send.record(sent(A))
        send.record(Result(B, Outcome.UNKNOWN_STATUS, detail="CANCELADO"))
        assert not send.can_retry and send.retry() == []


class TestInterrupted:
    def test_what_was_left_counts_as_a_failure_to_try_again(self):
        # Session lost on the second invoice: the rest never reached the portal
        send = run()
        send.record(sent(A))
        left = send.interrupt()
        assert [result.item for result in left] == [B, C]
        assert all(result.outcome is Outcome.CONNECTION for result in left)
        assert send.finished == 3 and send.totals() == (1, 0, 2) and send.failed_nfes() == [8, 9]
        assert send.can_retry and send.retry() == [B, C]

    def test_the_row_says_the_send_stopped(self):
        send = run()
        send.interrupt()
        assert send.rows(0, Phase.DONE)[0].detail == "o envio parou antes desta NF-e · continua na pasta"

    def test_nothing_left(self):
        send = run()
        for item in (A, B, C):
            send.record(sent(item))
        assert send.interrupt() == []

    def test_no_retry_with_the_session_lost(self):
        # The same dead session would fail again at once: logging in again comes first
        send = run()
        send.interrupt()
        assert send.can_retry
        send.lose_session()
        assert not send.can_retry


class TestLookup:
    def test_rows_find_each_item_by_name(self):
        # Many photos on one date: the table is rebuilt after every result
        items = [Item(f"{n}.jpg", n, D14) for n in range(300)]
        send = SendRun([Group(D14, tuple(item.name for item in items))], items, ROOT)
        assert [row.nfe for row in send.rows(0, Phase.RUNNING)][:2] == ["0", "1"]


class TestCards:
    def test_waiting(self):
        assert run().card(1, Phase.RUNNING) == Card("15/11/2026", "Na fila", Tone.NEUTRAL, 0, 1, "1 canhoto")

    def test_the_group_under_way(self):
        send = run()
        send.record(sent(A))
        assert send.card(0, Phase.RUNNING) == Card("14/11/2026", "Enviando 1 de 2", Tone.INFO, 1, 2, "2 canhotos")

    def test_paused_in_the_middle(self):
        send = run()
        send.record(sent(A))
        assert send.card(0, Phase.PAUSED).state == "1 de 2"

    def test_done(self):
        send = run()
        send.record(sent(A))
        send.record(Result(B, Outcome.APPROVED, day=D14, filed=ROOT / "x.jpg"))
        assert send.card(0, Phase.RUNNING) == Card(
            "14/11/2026", "Concluído", Tone.OK, 2, 2, "2 canhotos · 1 já aprovada",
        )

    def test_done_with_failures(self):
        send = run()
        send.record(Result(A, Outcome.CONNECTION))
        send.record(Result(B, Outcome.REFUSED, detail="x"))
        card = send.card(0, Phase.DONE)
        assert (card.state, card.tone, card.done) == ("2 com falha", Tone.WARNING, 2)


class TestRows:
    def test_queued_and_sending(self):
        send = run()
        assert send.rows(0, Phase.RUNNING) == [
            Row(1, "7", "Enviando…", Tone.INFO, "enviando a imagem", True),
            Row(2, "8", "Na fila", Tone.NEUTRAL, "aguardando", False),
        ]

    def test_paused_nothing_is_being_sent(self):
        assert run().rows(0, Phase.PAUSED)[0] == Row(1, "7", "Na fila", Tone.NEUTRAL, "aguardando", False)

    def test_sent_shows_where_the_image_went(self):
        send = run()
        send.record(sent(A))
        assert send.rows(0, Phase.RUNNING)[0] == Row(1, "7", "Enviado", Tone.OK, "enviados/2026-11-14/7.jpg", False)

    def test_a_portal_date_that_changed_is_told(self):
        send = run()
        send.record(sent(A, day=D15, notice="data do sistema: 15/11"))
        assert send.rows(0, Phase.RUNNING)[0].detail == "enviados/2026-11-15/7.jpg · data do sistema: 15/11"

    def test_a_photo_that_could_not_be_moved(self):
        send = run()
        send.record(Result(A, Outcome.SENT, day=D14))
        assert send.rows(0, Phase.RUNNING)[0].detail == "a foto não pôde ser movida, continua na pasta"

    @pytest.mark.parametrize("result, label, tone, detail", [
        (Result(A, Outcome.APPROVED, day=D14, filed=ROOT / "ja-aprovadas" / "2026-11-14" / "7.jpg"),
         "Já aprovada", Tone.NEUTRAL, "ja-aprovadas/2026-11-14/7.jpg"),
        (Result(A, Outcome.UNKNOWN_STATUS, detail="CANCELADO"),
         "Status desconhecido", Tone.WARNING, "status no portal: CANCELADO · continua na pasta"),
        (Result(A, Outcome.NOT_FOUND), "Não encontrada", Tone.ERROR,
         "o portal não encontrou a NF-e · continua na pasta"),
        (Result(A, Outcome.REFUSED, detail="Canhoto já possui imagem"), "Recusada", Tone.ERROR,
         "Canhoto já possui imagem · continua na pasta"),
        (Result(A, Outcome.CONNECTION), "Falha de conexão", Tone.CONNECTION,
         "o portal não respondeu · continua na pasta"),
    ])
    def test_each_result(self, result, label, tone, detail):
        send = run()
        send.record(result)
        row = send.rows(0, Phase.DONE)[0]
        assert (row.label, row.tone, row.detail) == (label, tone, detail)
