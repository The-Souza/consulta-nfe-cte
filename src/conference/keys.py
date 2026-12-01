"""The keyboard of the review (R16): which key does what, with the cursor in a field or out of the fields."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Step:
    """↑/↓: the photo before or after in the list."""

    offset: int


@dataclass(frozen=True)
class PickDate:
    """1–9: the batch date with that number, as its button."""

    number: int


@dataclass(frozen=True)
class Confirm:
    """Enter: "Confirmar e próxima" (R17), after applying what is typed."""


@dataclass(frozen=True)
class Undo:
    """Esc in a field: back to the stored value, and out of the field."""


Action = Step | PickDate | Confirm | Undo

_ENTER = {"Return", "KP_Enter"}
_STEPS = {"Up": -1, "Down": 1, "KP_Up": -1, "KP_Down": 1}  # also the keypad with NumLock off


def _digit(keysym: str) -> int | None:
    """1–9 of the main keys or of the numeric keypad."""
    key = keysym.removeprefix("KP_")
    return int(key) if len(key) == 1 and key in "123456789" else None


def key_action(keysym: str, in_field: bool, modified: bool = False) -> Action | None:
    """What a key does. In a field the keys type (a 1 in the NF-e is a digit, not a date): only Enter and Esc
    act there (R16). With Ctrl or Alt (`modified`) no key is a shortcut: Ctrl+1 belongs to another program."""
    if modified:
        return None
    if keysym in _ENTER:
        return Confirm()
    if in_field:
        return Undo() if keysym == "Escape" else None
    if keysym in _STEPS:
        return Step(_STEPS[keysym])
    digit = _digit(keysym)
    return PickDate(digit) if digit is not None else None
