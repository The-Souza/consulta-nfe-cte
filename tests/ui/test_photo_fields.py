import pytest

from conference.dates import mask as date_mask
from conference.nfe import nfe_mask
from ui.conference.photo_fields import cursor_after


@pytest.mark.parametrize(("mask", "text", "position", "expected"), [
    (nfe_mask, "43a96", 3, 2),  # a letter typed in the middle is dropped and the cursor stays after the 3
    (nfe_mask, "012345", 0, 0),  # the 4 deleted from "4012345": the cursor stays at the start
    (date_mask, "1411/2026", 2, 2),  # the slash after the day deleted: it comes back, the cursor stays after 14
    (date_mask, "1411", 4, 5),  # the mask adds a slash before the cursor
    (nfe_mask, "4396825", 7, 7),
])
def test_the_cursor_stays_where_it_was_typed(mask, text, position, expected):
    """Editing in the middle of a field (#74): the cursor must not jump to the end when the mask rewrites it."""
    assert cursor_after(mask, text, position) == expected
