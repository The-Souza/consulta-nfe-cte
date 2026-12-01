"""Invoice numbers typed during the review: 1 to 9 digits, as printed on the stub (R11)."""

from conference.photo import MAX_NFE

_MAX_DIGITS = len(str(MAX_NFE))
# Only 0–9: str.isdigit() also takes "²" (AltGr+2 on the ABNT2 keyboard), which int() then refuses.
_DIGITS = frozenset("0123456789")


class NfeError(ValueError):
    """The text is not a valid invoice number; the message is shown next to the field."""


def nfe_mask(text: str) -> str:
    """Only the digits, on every keystroke, with no leading zero: no invoice number starts with one, and the
    zeros printed before it on the stub are not typed. Not cut at nine: a pasted access key must be refused by
    parse_nfe, not turned into its first nine digits, another invoice's number."""
    return "".join(char for char in text if char in _DIGITS).lstrip("0")


def parse_nfe(text: str) -> int | None:
    """The number in `text`, or None when it is empty. Leading zeros, as printed on the stub, are ignored."""
    text = text.strip()
    if not text:
        return None
    if not set(text) <= _DIGITS or len(text) > _MAX_DIGITS or int(text) == 0:
        raise NfeError("NF-e inválida")
    return int(text)
