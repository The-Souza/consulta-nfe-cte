import pytest

from conference.compare import duplicate_notice, sharper, sharpness_label
from conference.photo import Photo
from utils.status import Tone


def p(name: str, sharpness: float) -> Photo:
    return Photo(name=name, file_hash=name, nfe=1, sharpness=sharpness)


class TestSharper:
    def test_the_higher_measure_is_the_sharper_photo(self):
        assert sharper(p("a.jpg", 120.0), p("b.jpg", 80.0)) == "a.jpg"
        assert sharper(p("a.jpg", 80.0), p("b.jpg", 120.0)) == "b.jpg"

    def test_a_tie_has_no_sharper_photo(self):
        assert sharper(p("a.jpg", 95.5), p("b.jpg", 95.5)) is None

    @pytest.mark.parametrize("first, second", [(0.0, 80.0), (80.0, 0.0), (0.0, 0.0)])
    def test_a_photo_not_measured_compares_with_nothing(self, first, second):
        """A photo that could not be read has no measure: calling the other one sharper would be a guess."""
        assert sharper(p("a.jpg", first), p("b.jpg", second)) is None


class TestSharpnessLabel:
    def test_the_sharper_photo(self):
        assert sharpness_label(p("a.jpg", 120.0), p("b.jpg", 80.0)) == ("maior que a da outra", Tone.OK)

    def test_the_less_sharp_photo(self):
        assert sharpness_label(p("b.jpg", 80.0), p("a.jpg", 120.0)) == ("menor que a da outra", Tone.WARNING)

    def test_a_tie(self):
        assert sharpness_label(p("a.jpg", 95.5), p("b.jpg", 95.5)) == ("igual à da outra", Tone.NEUTRAL)

    @pytest.mark.parametrize("this, other", [(0.0, 80.0), (80.0, 0.0)])
    def test_without_a_measure_on_either_side(self, this, other):
        assert sharpness_label(p("a.jpg", this), p("b.jpg", other)) == ("não medida", Tone.NEUTRAL)


def test_duplicate_notice_names_the_invoice_and_the_other_photo():
    assert duplicate_notice(4396825, "IMG-20261114-WA0012.jpg") == (
        "A NF-e 4396825 já está em outra foto (IMG-20261114-WA0012.jpg). "
        "Provavelmente o motorista mandou duas vezes."
    )


def test_duplicate_notice_shortens_a_long_file_name_in_the_middle():
    name = "WhatsApp Image 2026-11-14 at 10.32.15 (1) - copia - copia.jpeg"
    notice = duplicate_notice(1, name)
    assert "…" in notice and name not in notice
    assert notice.startswith("A NF-e 1 já está em outra foto (WhatsApp")
