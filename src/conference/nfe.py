"""Invoice numbers typed during the review: 1 to 9 digits, as printed on the stub (R11)."""

from conference.photo import MAX_NFE

_MAX_DIGITS = len(str(MAX_NFE))
# Only 0–9: str.isdigit() also takes "²" (AltGr+2 on the ABNT2 keyboard), which int() then refuses.
_DIGITS = frozenset("0123456789")


class NfeError(ValueError):
    """The text is not a valid invoice number; the message is shown next to the field."""


def nfe_mask(text: str) -> str:
    """Only the digits, on every keystroke. Not cut at nine: a pasted access key must be refused by parse_nfe,
    not turned into its first nine digits, another invoice's number. A leading zero is not removed here: one left
    by deleting the first digit ("4012345" → "012345") must stay in view, not vanish and change the number."""
    return "".join(char for char in text if char in _DIGITS)


def refuses_key(char: str, position: int) -> bool:
    """A zero typed at the start of the field: no invoice number starts with one, and the zeros printed before
    it on the stub are not typed."""
    return char == "0" and position == 0


def parse_nfe(text: str) -> int | None:
    """The number in `text`, or None when it is empty. No invoice number starts with zero (nor is zero)."""
    text = text.strip()
    if not text:
        return None
    # A leading zero is refused, not dropped: one left by deleting the first digit would save another invoice
    if not set(text) <= _DIGITS or len(text) > _MAX_DIGITS or text.startswith("0"):
        raise NfeError("NF-e inválida")
    return int(text)
