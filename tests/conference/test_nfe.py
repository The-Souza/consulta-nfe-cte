import pytest

from conference.nfe import NfeError, nfe_mask, parse_nfe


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

    @pytest.mark.parametrize(("typed", "shown"), [
        ("004396825", "4396825"),
        ("0", ""),
        ("00", ""),
        ("4300", "4300"),
    ])
    def test_takes_no_leading_zero(self, typed, shown):
        """No invoice number starts with zero: the zeros printed before it on the stub are not typed."""
        assert nfe_mask(typed) == shown

    def test_a_pasted_access_key_is_refused_not_cut(self):
        key = "35261147508411000000550010043968251000000000"
        with pytest.raises(NfeError):
            parse_nfe(nfe_mask(key))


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
