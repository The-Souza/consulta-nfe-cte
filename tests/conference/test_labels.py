from datetime import date, datetime

import pytest

from conference.batch import Chip, ConfirmResult, DateResult, Summary
from conference.labels import (
    chip_tone,
    confirm_result_message,
    date_origin,
    date_result_message,
    fields_of,
    hint_label,
    nfe_origin,
    panel_title,
    position_label,
    row_values,
    selection_label,
    send_label,
    status_tone,
    summary_parts,
)
from conference.photo import Photo, Status, SystemInfo
from utils.status import Tone

NOV_14, NOV_15, NOV_16, NOV_17, NOV_18 = (date(2026, 11, d) for d in range(14, 19))
LONG_NAME = "WhatsApp Image 2026-11-14 at 18.42.07 (1).jpeg"


class TestNfeOrigin:
    """Where the number in the field came from (R11)."""

    def test_read_from_the_qr_code_is_a_valid_key(self):
        assert nfe_origin(Photo("a.jpg", "h", nfe=1, nfe_source="qr")) == ("QR code · chave válida", Tone.OK)

    def test_read_by_ocr_asks_to_check_it(self):
        assert nfe_origin(Photo("a.jpg", "h", nfe=1, nfe_source="ocr")) == ("lida pelo OCR, confira", Tone.WARNING)

    def test_typed_by_the_user_is_corrected(self):
        assert nfe_origin(Photo("a.jpg", "h", nfe=1, nfe_source="typed")) == ("corrigida", Tone.NEUTRAL)

    def test_without_a_number_it_was_not_read(self):
        assert nfe_origin(Photo("a.jpg", "h")) == ("não lida", Tone.ERROR)

    def test_a_number_without_a_recorded_origin_asks_to_check_it(self):
        """Not "não lida" in red under a filled field."""
        assert nfe_origin(Photo("a.jpg", "h", nfe=1)) == ("lida pelo OCR, confira", Tone.WARNING)

    def test_an_unknown_origin_asks_to_check_it(self):
        """A progress file edited by hand must not break every redraw of the screen."""
        assert nfe_origin(Photo("a.jpg", "h", nfe=1, nfe_source="QR")) == ("lida pelo OCR, confira", Tone.WARNING)


class TestDateOrigin:
    """Where the date in the field came from (R12, R14)."""

    def test_from_the_portal_it_is_locked(self):
        photo = Photo("a.jpg", "h", system=SystemInfo("found", NOV_14, datetime(2026, 11, 25)))
        assert date_origin(photo) == ("do sistema, não é alterada", Tone.INFO)

    def test_typed_by_the_user(self):
        assert date_origin(Photo("a.jpg", "h", typed_date=NOV_14)) == ("digitada", Tone.NEUTRAL)

    def test_without_a_date_it_is_missing(self):
        assert date_origin(Photo("a.jpg", "h")) == ("falta", Tone.WARNING)

    def test_the_portal_without_a_date_leaves_it_to_type(self):
        photo = Photo("a.jpg", "h", system=SystemInfo("found", None, datetime(2026, 11, 25)))
        assert date_origin(photo) == ("falta", Tone.WARNING)


class TestHintLabel:
    """The date hint from the file name (R13)."""

    def test_a_whatsapp_photo_says_when_it_was_received(self):
        assert hint_label(LONG_NAME) == "Foto recebida no WhatsApp em 14/11 às 18:42"

    def test_a_name_without_a_date_has_no_hint(self):
        assert hint_label("canhoto.jpg") is None


class TestFieldsOf:
    """What the fields of the open photo show (R11–R13)."""

    def test_a_read_photo_with_a_typed_date(self):
        photo = Photo(LONG_NAME, "h", nfe=4396825, nfe_source="qr", typed_date=NOV_14)
        fields = fields_of(photo, Status.TO_CHECK, [NOV_14, NOV_15])
        assert fields.nfe == "4396825" and fields.nfe_origin == ("QR code · chave válida", Tone.OK)
        assert not fields.nfe_alert
        assert fields.date == "14/11/2026" and fields.date_origin == ("digitada", Tone.NEUTRAL)
        assert not fields.date_locked
        assert fields.batch_dates == (NOV_14, NOV_15)
        assert fields.hint == "Foto recebida no WhatsApp em 14/11 às 18:42"

    def test_an_unread_photo_has_empty_fields_and_a_red_number(self):
        fields = fields_of(Photo("a.jpg", "h"), Status.UNREAD, [])
        assert fields.nfe == "" and fields.nfe_alert
        assert fields.date == "" and fields.date_origin == ("falta", Tone.WARNING)
        assert fields.hint is None

    def test_a_duplicate_has_a_red_number(self):
        photo = Photo("a.jpg", "h", nfe=1, nfe_source="qr")
        assert fields_of(photo, Status.DUPLICATE, []).nfe_alert

    def test_a_system_date_is_locked(self):
        photo = Photo("a.jpg", "h", nfe=1, nfe_source="qr",
                      system=SystemInfo("found", NOV_15, datetime(2026, 11, 25)))
        fields = fields_of(photo, Status.TO_CHECK, [NOV_15])
        assert fields.date == "15/11/2026" and fields.date_locked

    def test_only_the_first_nine_batch_dates_have_buttons(self):
        """They match the 1–9 shortcuts."""
        dates = [date(2026, 11, day) for day in range(1, 13)]
        assert fields_of(Photo("a.jpg", "h"), Status.UNREAD, dates).batch_dates == tuple(dates[:9])


class TestRow:
    def test_a_read_photo_shows_its_number_name_date_and_status(self):
        photo = Photo("a.jpg", "h", nfe=4406833, typed_date=NOV_14)
        assert row_values(photo, Status.TO_CHECK) == ("4406833", "a.jpg", "14/11", "A conferir")

    def test_an_unread_photo_says_so_and_has_no_date(self):
        assert row_values(Photo("a.jpg", "h"), Status.UNREAD) == ("Não lida", "a.jpg", "—", "Não lida")

    def test_the_system_date_is_shown(self):
        photo = Photo("a.jpg", "h", nfe=1, system=SystemInfo("found", NOV_15, datetime(2026, 11, 20)))
        assert row_values(photo, Status.TO_CHECK)[2] == "15/11"

    def test_a_long_name_is_cut_in_the_middle(self):
        assert row_values(Photo(LONG_NAME, "h"), Status.UNREAD)[1] == "WhatsApp Image 2026-11-1…(1).jpeg"

    def test_the_name_can_be_cut_shorter_for_a_narrow_list(self):
        assert len(row_values(Photo(LONG_NAME, "h"), Status.UNREAD, name_length=24)[1]) == 24


class TestTone:
    @pytest.mark.parametrize(("status", "tone"), [
        (Status.UNREAD, Tone.ERROR),
        (Status.DUPLICATE, Tone.ERROR),
        (Status.NO_DATE, Tone.WARNING),
        (Status.TO_CHECK, Tone.INFO),
        (Status.READY, Tone.OK),
        (Status.DISCARDED, Tone.NEUTRAL),
    ])
    def test_each_status_has_the_design_color(self, status, tone):
        assert status_tone(status) is tone


class TestSummary:
    def test_nothing_loaded_says_nothing(self):
        assert summary_parts(Summary(0, [], 0)) == ("", "")

    def test_only_pending_photos(self):
        assert summary_parts(Summary(0, [], 5)) == ("Nenhuma pronta", " · 5 pendentes ficam na lista")

    def test_one_pending_photo_is_singular(self):
        assert summary_parts(Summary(0, [], 1)) == ("Nenhuma pronta", " · 1 pendente fica na lista")

    def test_one_ready_photo_is_singular(self):
        assert summary_parts(Summary(1, [NOV_14], 0)) == ("1 pronta", " em 14/11")

    def test_ready_photos_list_their_dates(self):
        assert summary_parts(Summary(3, [NOV_14, NOV_15], 2)) == (
            "3 prontas", " em 14/11, 15/11 · 2 pendentes ficam na lista")

    def test_many_dates_are_cut_after_four(self):
        dates = [NOV_14, NOV_15, NOV_16, NOV_17, NOV_18, date(2026, 11, 19)]
        assert summary_parts(Summary(6, dates, 0)) == ("6 prontas", " em 14/11, 15/11, 16/11, 17/11 e mais 2")


class TestChipTone:
    @pytest.mark.parametrize(("chip", "tone"), [
        (Chip.ALL, None),
        (Chip.ATTENTION, Tone.ERROR),
        (Chip.NO_DATE, Tone.WARNING),
        (Chip.TO_CHECK, Tone.INFO),
        (Chip.READY, Tone.OK),
    ])
    def test_each_chip_has_the_design_dot(self, chip, tone):
        assert chip_tone(chip) is tone


@pytest.mark.parametrize(("count", "label"), [(1, "1 selecionada"), (3, "3 selecionadas")])
def test_selection_label(count, label):
    assert selection_label(count) == label


@pytest.mark.parametrize(("count", "hidden", "label"), [
    (5, 3, "5 selecionadas · 3 fora do filtro"),
    (1, 1, "1 selecionada · 1 fora do filtro"),
])
def test_the_selection_says_how_many_the_filter_hides(count, hidden, label):
    """The batch actions apply to every checked photo, also those the filter hides (#51)."""
    assert selection_label(count, hidden) == label


class TestBatchResults:
    """What a batch action did, and what it left out and why (#51)."""

    @pytest.mark.parametrize(("result", "message"), [
        (DateResult(3, 0), "Data 14/11 aplicada em 3 fotos."),
        (DateResult(1, 0), "Data 14/11 aplicada em 1 foto."),
        (DateResult(3, 2), "Data 14/11 aplicada em 3 fotos. 2 com data do sistema ficaram como estavam."),
        (DateResult(3, 1), "Data 14/11 aplicada em 3 fotos. 1 com data do sistema ficou como estava."),
        (DateResult(0, 2), "Nenhuma foto mudou: as 2 têm data do sistema."),
        (DateResult(0, 1), "Nenhuma foto mudou: ela tem data do sistema."),
        (DateResult(0, 0), "Nenhuma foto mudou: todas já tinham essa data."),
    ])
    def test_applying_a_date(self, result, message):
        assert date_result_message(result, NOV_14) == message

    @pytest.mark.parametrize(("result", "message"), [
        (ConfirmResult(3, 0, 0), "3 fotos marcadas como conferidas."),
        (ConfirmResult(1, 0, 0), "1 foto marcada como conferida."),
        (ConfirmResult(3, 2, 1), "3 fotos marcadas como conferidas. 2 ficaram de fora: falta NF-e ou data. "
                                 "1 é duplicata: compare antes de confirmar."),
        (ConfirmResult(0, 1, 0), "1 ficou de fora: falta NF-e ou data."),
        (ConfirmResult(0, 0, 2), "2 são duplicatas: compare antes de confirmar."),
        (ConfirmResult(0, 0, 0), "Nenhuma foto mudou: todas já estavam conferidas."),
    ])
    def test_marking_as_checked(self, result, message):
        assert confirm_result_message(result) == message


class TestPanel:
    def test_the_title_shows_the_invoice(self):
        assert panel_title(Photo("a.jpg", "h", nfe=4396825)) == "NF-e 4396825"

    def test_an_unread_photo_says_so(self):
        assert panel_title(Photo("a.jpg", "h")) == "NF-e não lida"

    def test_the_position_in_the_review(self):
        assert position_label(2, 10) == "3 de 10"

    def test_a_photo_outside_the_filter_shows_no_position(self):
        assert position_label(None, 10) == ""


class TestSendLabel:
    @pytest.mark.parametrize(("ready", "label"), [
        (0, "Enviar canhotos"),
        (1, "Enviar 1 canhoto"),
        (12, "Enviar 12 canhotos"),
    ])
    def test_the_button_counts_the_ready_photos(self, ready, label):
        assert send_label(ready) == label
