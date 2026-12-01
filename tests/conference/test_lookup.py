from datetime import date, datetime

import pytest

from conference.lookup import apply_answer, system_notice, to_check
from conference.photo import Photo, SystemInfo
from utils.status import Tone

AT = datetime(2026, 12, 1, 9, 0)
D14, D15 = date(2026, 11, 14), date(2026, 11, 15)


def info(state, delivery=None, status=None) -> SystemInfo:
    return SystemInfo(state, delivery, AT, status)


class TestToCheck:
    """Which invoices go to the portal (R14, R15)."""

    def test_photos_without_an_answer_are_checked_once_each_in_order(self):
        photos = [Photo("a.jpg", "h", nfe=2), Photo("b.jpg", "h", nfe=1), Photo("c.jpg", "h", nfe=2)]
        assert to_check(photos) == [2, 1]

    def test_an_unavailable_answer_is_asked_again_when_retrying(self):
        """When the photo is opened (R14): that is when an "indisponível" is tried again."""
        assert to_check([Photo("a.jpg", "h", nfe=1, system=info("unavailable"))], retry=True) == [1]

    def test_an_unavailable_answer_is_not_asked_again_after_a_read(self):
        """With the portal down, every return to the window would ask again for all of them."""
        assert to_check([Photo("a.jpg", "h", nfe=1, system=info("unavailable"))]) == []

    @pytest.mark.parametrize("state", ["found", "not_found", "approved", "other"])
    def test_a_saved_answer_is_not_asked_again(self, state):
        """R15: the progress keeps it, so reopening the app does not hit the portal again."""
        assert to_check([Photo("a.jpg", "h", nfe=1, system=info(state))]) == []

    def test_unread_and_discarded_photos_are_not_checked(self):
        photos = [Photo("a.jpg", "h"), Photo("b.jpg", "h", nfe=1, discarded=True)]
        assert to_check(photos) == []


class TestApplyAnswer:
    """An answer reaches every photo that still has the invoice (R14)."""

    def test_every_photo_with_the_invoice_gets_it(self):
        photos = [Photo("a.jpg", "h", nfe=1), Photo("b.jpg", "h", nfe=1), Photo("c.jpg", "h", nfe=2)]
        assert apply_answer(photos, 1, info("found", D14)) == ["a.jpg", "b.jpg"]
        assert photos[0].date == D14 and photos[0].date_locked and photos[2].system is None

    def test_a_photo_whose_number_changed_meanwhile_ignores_it(self):
        photo = Photo("a.jpg", "h", nfe=5)
        assert apply_answer([photo], 1, info("found", D14)) == []
        assert photo.system is None

    def test_a_confirmed_photo_whose_date_changes_is_to_check_again(self):
        """It was confirmed with another date: the portal's always wins, so it is reviewed again."""
        photo = Photo("a.jpg", "h", nfe=1, typed_date=D15, confirmed=True)
        apply_answer([photo], 1, info("found", D14))
        assert photo.date == D14 and not photo.confirmed

    def test_a_confirmed_photo_keeps_it_when_the_date_stays(self):
        photo = Photo("a.jpg", "h", nfe=1, typed_date=D14, confirmed=True)
        apply_answer([photo], 1, info("found", D14))
        assert photo.confirmed

    def test_no_date_in_the_portal_keeps_the_typed_one(self):
        photo = Photo("a.jpg", "h", nfe=1, typed_date=D15, confirmed=True)
        apply_answer([photo], 1, info("found"))
        assert photo.date == D15 and not photo.date_locked and photo.confirmed

    def test_an_unavailable_portal_does_not_wipe_a_saved_answer(self):
        """A duplicate of a ready photo is checked while the portal times out: the ready one keeps its date."""
        ready = Photo("a.jpg", "h", nfe=1, system=info("found", D14), confirmed=True)
        new = Photo("b.jpg", "h", nfe=1)
        assert apply_answer([ready, new], 1, info("unavailable")) == ["b.jpg"]
        assert ready.date == D14 and ready.confirmed and new.system.state == "unavailable"

    def test_a_real_answer_replaces_an_unavailable_one(self):
        photo = Photo("a.jpg", "h", nfe=1, system=info("unavailable"))
        apply_answer([photo], 1, info("found", D14))
        assert photo.date == D14

    def test_a_discarded_photo_is_left_alone(self):
        photo = Photo("a.jpg", "h", nfe=1, discarded=True)
        assert apply_answer([photo], 1, info("found", D14)) == []


class TestSystemNotice:
    """The line under the photo title (R14)."""

    @pytest.mark.parametrize(("answer", "notice"), [
        (info("not_found"), ("Não encontrada no sistema.", Tone.WARNING)),
        (info("approved", status="APROVADO"), ("Já aprovada no sistema, não aceita imagem.", Tone.ERROR)),
        (info("other", status="CANCELADO"), ("Status no sistema: CANCELADO, não será enviado.", Tone.ERROR)),
        (info("other"), ("Status no sistema desconhecido, não será enviado.", Tone.ERROR)),
        (info("unavailable"), ("Sistema indisponível agora. A data pode ser digitada.", Tone.CONNECTION)),
    ])
    def test_each_answer_has_its_notice(self, answer, notice):
        assert system_notice(Photo("a.jpg", "h", nfe=1, system=answer), checking=True) == notice

    def test_a_found_invoice_needs_no_notice(self):
        assert system_notice(Photo("a.jpg", "h", nfe=1, system=info("found", D14)), checking=True) is None

    def test_while_waiting_for_the_answer(self):
        assert system_notice(Photo("a.jpg", "h", nfe=1), checking=True) == ("Consultando o sistema…", Tone.NEUTRAL)

    def test_without_checking_nothing_is_said(self):
        """No session, or it expired: no answer is coming."""
        assert system_notice(Photo("a.jpg", "h", nfe=1), checking=False) is None

    def test_an_unread_photo_has_no_notice(self):
        assert system_notice(Photo("a.jpg", "h"), checking=True) is None
