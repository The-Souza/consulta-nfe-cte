from datetime import date

import pytest

from conference.send import Group
from conference.send_labels import already_sent_note, group_line, pending_note, summary_title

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


@pytest.mark.parametrize("count, note", [
    (0, None),
    (1, "1 já aparece como enviada · o portal decide"),
    (3, "3 já aparecem como enviadas · o portal decide"),
])
def test_invoices_already_filed_are_told_not_held_back(count, note):
    assert already_sent_note(count) == note
