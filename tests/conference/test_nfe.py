import pytest

from conference.nfe import NfeError, nfe_mask, parse_nfe


class TestMask:
    """The field takes only digits, at most nine, as the number printed on the stub (R11)."""

    @pytest.mark.parametrize(("typed", "shown"), [
        ("4396825", "4396825"),
        ("43a96 825", "4396825"),
        ("4.396.825", "4396825"),
        ("1234567890", "123456789"),
        ("", ""),
        ("4396825²", "4396825"),  # AltGr+2 on the ABNT2 keyboard: a digit to Python, not a number
        ("٤٣", ""),
    ])
    def test_keeps_up_to_nine_digits(self, typed, shown):
        assert nfe_mask(typed) == shown


class TestParse:
    def test_a_number_is_read(self):
        assert parse_nfe("4396825") == 4396825

    def test_leading_zeros_as_printed_on_the_stub_are_ignored(self):
        assert parse_nfe("004396825") == 4396825

    @pytest.mark.parametrize("text", ["", "   "])
    def test_an_empty_field_has_no_number(self, text):
        assert parse_nfe(text) is None

    @pytest.mark.parametrize("text", ["0", "000", "1234567890", "12a", "43²", "٤٣"])
    def test_zero_too_long_or_not_digits_is_refused(self, text):
        with pytest.raises(NfeError):
            parse_nfe(text)
