from datetime import date

import pytest

from conference.send import Group
from conference.send_labels import (
    already_sent_note,
    fail_text,
    group_line,
    back_text,
    headline,
    panel_notice,
    pending_note,
    sent_notice,
    subline,
    summary_title,
    totals_text,
)
from conference.send_run import Phase
from utils.status import Tone

D14 = date(2026, 11, 14)


@pytest.mark.parametrize("count, title", [(1, "Enviar 1 canhoto?"), (23, "Enviar 23 canhotos?")])
def test_the_title_counts_the_photos(count, title):
    assert summary_title(count) == title


@pytest.mark.parametrize("names, count", [(("a",), "1 canhoto"), (("a", "b", "c"), "3 canhotos")])
def test_one_line_per_delivery_date(names, count):
    assert group_line(Group(D14, names)) == ("14/11/2026", count)


@pytest.mark.parametrize("pending, note", [
    (0, None),
    (1, "1 pendente fica na conferência"),
    (2, "2 pendentes ficam na conferência"),
])
def test_the_pending_photos_stay(pending, note):
    assert pending_note(pending) == note


@pytest.mark.parametrize("phase, failed, text", [
    (Phase.RUNNING, 0, "Enviando canhotos…"),
    (Phase.PAUSING, 0, "Pausando…"),
    (Phase.PAUSED, 0, "Envio pausado"),
    (Phase.DONE, 0, "Envio concluído"),
    (Phase.DONE, 1, "Envio concluído, com 1 falha"),
    (Phase.DONE, 3, "Envio concluído, com 3 falhas"),
    (Phase.STOPPED, 3, "Envio interrompido"),
])
def test_headline(phase, failed, text):
    assert headline(phase, failed) == text


@pytest.mark.parametrize("phase, remaining, text", [
    (Phase.RUNNING, 4, "não feche o app durante o envio"),
    (Phase.PAUSED, 4, "não feche o app durante o envio"),
    (Phase.DONE, 0, None),
    (Phase.DONE, 1, "1 foto continua na conferência"),
    (Phase.DONE, 4, "4 fotos continuam na conferência"),
    (Phase.STOPPED, 4, "4 fotos continuam na conferência"),
])
def test_subline(phase, remaining, text):
    assert subline(phase, remaining) == text


@pytest.mark.parametrize("pending, text", [
    (2, "Voltar às 2 pendentes"),
    (1, "Voltar à 1 pendente"),
    (0, "Voltar à conferência"),  # only failures stayed
])
def test_back_text(pending, text):
    assert back_text(pending) == text


@pytest.mark.parametrize("totals, text", [
    ((1, 1, 1), "1 enviado · 1 já aprovada · 1 com falha"),
    ((5, 0, 2), "5 enviados · 0 já aprovadas · 2 com falha"),
])
def test_totals(totals, text):
    assert totals_text(*totals) == text


@pytest.mark.parametrize("nfes, text", [
    ([], None),
    ([7], "NF-e 7 não foi enviada."),
    ([7, 8, 9], "NF-e 7, 8 e 9 não foram enviadas."),
    ([1, 2, 3, 4, 5, 6, 7], "NF-e 1, 2, 3, 4, 5 e mais 2 não foram enviadas."),
])
def test_what_was_not_sent(nfes, text):
    assert fail_text(nfes) == text


@pytest.mark.parametrize("count, note", [
    (0, None),
    (1, "1 já aparece como enviada · o portal decide"),
    (3, "3 já aparecem como enviadas · o portal decide"),
])
def test_invoices_already_filed_are_told_not_held_back(count, note):
    assert already_sent_note(count) == note


@pytest.mark.parametrize("nfe, index, notice", [
    (None, {123: D14}, None),
    (456, {123: D14}, None),
    (123, {}, None),
    (123, {123: D14}, ("Já enviada em 14/11.", Tone.WARNING)),
    # A folder of another year: the day alone would read as this year's
    (123, {123: date(2025, 12, 20)}, ("Já enviada em 20/12/2025.", Tone.WARNING)),
])
def test_panel_tells_an_invoice_already_filed(nfe, index, notice):
    assert sent_notice(nfe, index, today=date(2026, 12, 4)) == notice


SENT = ("Já enviada em 14/11.", Tone.WARNING)
REFUSED = ("Já aprovada no sistema, não aceita imagem.", Tone.ERROR)
CHECKING = ("Consultando o sistema…", Tone.NEUTRAL)
UNAVAILABLE = ("Sistema indisponível agora. A data pode ser digitada.", Tone.CONNECTION)


@pytest.mark.parametrize("sent, portal, shown", [
    (None, None, None),
    (None, CHECKING, CHECKING),
    (SENT, None, SENT),
    # Already filed takes the place of the portal's other notices (R2)
    (SENT, CHECKING, SENT),
    (SENT, UNAVAILABLE, SENT),
    # The portal saying the photo will not go is never covered
    (SENT, REFUSED, REFUSED),
    (None, REFUSED, REFUSED),
])
def test_panel_shows_one_notice(sent, portal, shown):
    assert panel_notice(sent, portal) == shown
