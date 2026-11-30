"""Invoice numbers typed during the review: 1 to 9 digits, as printed on the stub (R11)."""

from conference.photo import MAX_NFE

_MAX_DIGITS = len(str(MAX_NFE))


class NfeError(ValueError):
    """The text is not a valid invoice number; the message is shown next to the field."""


def nfe_mask(text: str) -> str:
    """Only the digits, at most nine, on every keystroke."""
    return "".join(char for char in text if char.isdigit())[:_MAX_DIGITS]


def parse_nfe(text: str) -> int | None:
    """The number in `text`, or None when it is empty. Leading zeros, as printed on the stub, are ignored."""
    text = text.strip()
    if not text:
        return None
    if not text.isdigit() or len(text) > _MAX_DIGITS or int(text) == 0:
        raise NfeError("NF-e inválida")
    return int(text)
