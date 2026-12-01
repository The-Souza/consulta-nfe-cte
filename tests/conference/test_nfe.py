import pytest

from conference.nfe import NfeError, nfe_mask, parse_nfe, refuses_key


class TestMask:
    """The field takes only digits (R11). It does not cut them at nine: a pasted 44-digit access key would turn
    into another invoice's number without a word; parse_nfe refuses it instead."""

    @pytest.mark.parametrize(("typed", "shown"), [
        ("4396825", "4396825"),
        ("43a96 825", "4396825"),
        ("4.396.825", "4396825"),
        ("1234567890", "1234567890"),
        ("", ""),
        ("4396825²", "4396825"),  # AltGr+2 on the ABNT2 keyboard: a digit to Python, not a number
        ("٤٣", ""),
    ])
    def test_keeps_only_the_digits(self, typed, shown):
        assert nfe_mask(typed) == shown

    def test_a_zero_left_at_the_start_stays_in_view(self):
        """Deleting the 4 of "4012345" to type a 5: dropping the zero there would build another number unseen."""
        assert nfe_mask("012345") == "012345"


class TestLeadingZero:
    """No invoice number starts with zero: the key is refused at the start of the field (the zeros printed before
    the number on the stub are not typed)."""

    @pytest.mark.parametrize(("char", "position", "refused"), [
        ("0", 0, True),
        ("0", 3, False),
        ("4", 0, False),
        ("", 0, False),  # a key that types nothing (an arrow, Backspace)
    ])
    def test_a_zero_at_the_start_is_refused(self, char, position, refused):
        assert refuses_key(char, position) is refused

    def test_a_pasted_access_key_is_refused_not_cut(self):
        key = "35261147508411000000550010043968251000000000"
        with pytest.raises(NfeError):
            parse_nfe(nfe_mask(key))


class TestParse:
    def test_a_number_is_read(self):
        assert parse_nfe("4396825") == 4396825

    @pytest.mark.parametrize("text", ["012345", "004396825"])
    def test_a_leading_zero_is_refused(self, text):
        """No invoice number starts with zero. A zero left by deleting the first digit of "4012345" must not be
        dropped on applying, which would save another invoice (12345)."""
        with pytest.raises(NfeError):
            parse_nfe(text)

    @pytest.mark.parametrize("text", ["", "   "])
    def test_an_empty_field_has_no_number(self, text):
        assert parse_nfe(text) is None

    @pytest.mark.parametrize("text", ["0", "000", "1234567890", "12a", "43²", "٤٣"])
    def test_zero_too_long_or_not_digits_is_refused(self, text):
        with pytest.raises(NfeError):
            parse_nfe(text)
