import pytest

from conference.keys import Confirm, PickDate, Step, Undo, key_action


class TestOutsideTheFields:
    """The shortcuts of the review (R16), with the cursor out of the fields."""

    @pytest.mark.parametrize(("key", "action"), [
        ("Up", Step(-1)), ("Down", Step(1)),
        ("KP_Up", Step(-1)), ("KP_Down", Step(1)),  # the keypad with NumLock off
    ])
    def test_the_arrows_move_through_the_list(self, key, action):
        assert key_action(key, in_field=False) == action

    @pytest.mark.parametrize("key", ["1", "Down", "Return"])
    @pytest.mark.parametrize("in_field", [False, True])
    def test_a_key_with_ctrl_or_alt_is_not_a_shortcut(self, key, in_field):
        """Ctrl+1 of a screenshot tool must not put a date on the open photo."""
        assert key_action(key, in_field=in_field, modified=True) is None

    @pytest.mark.parametrize("digit", range(1, 10))
    def test_a_digit_picks_that_batch_date(self, digit):
        assert key_action(str(digit), in_field=False) == PickDate(digit)

    @pytest.mark.parametrize("digit", range(1, 10))
    def test_the_numeric_keypad_does_the_same(self, digit):
        assert key_action(f"KP_{digit}", in_field=False) == PickDate(digit)

    @pytest.mark.parametrize("key", ["Return", "KP_Enter"])
    def test_enter_confirms_and_goes_to_the_next(self, key):
        assert key_action(key, in_field=False) == Confirm()

    @pytest.mark.parametrize("key", ["0", "KP_0", "a", "Escape", "Left", "Tab", "space"])
    def test_other_keys_do_nothing(self, key):
        assert key_action(key, in_field=False) is None


class TestInAField:
    """With the cursor in a field, the keys type; only Enter and Esc act (R16)."""

    @pytest.mark.parametrize("key", ["1", "KP_1", "9", "Up", "Down", "a"])
    def test_digits_and_arrows_stay_in_the_field(self, key):
        assert key_action(key, in_field=True) is None

    @pytest.mark.parametrize("key", ["Return", "KP_Enter"])
    def test_enter_applies_and_confirms(self, key):
        assert key_action(key, in_field=True) == Confirm()

    def test_escape_undoes_what_was_typed(self):
        assert key_action("Escape", in_field=True) == Undo()
