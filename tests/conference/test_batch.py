from datetime import date, datetime

import pytest

from conference.batch import (
    Batch,
    Chip,
    ConfirmResult,
    DateResult,
    DuplicateUnresolved,
    MissingField,
    neighbors,
    reloaded,
    step_from,
)
from conference.photo import Photo, Status, SystemInfo

D13, D14, D15 = date(2026, 11, 13), date(2026, 11, 14), date(2026, 11, 15)


def p(name: str, nfe: int | None = None, typed: date | None = None, confirmed=False, system_date=None, **kw):
    system = SystemInfo("found", system_date, datetime(2026, 11, 25)) if system_date else None
    return Photo(name=name, file_hash=name, nfe=nfe, nfe_source="qr" if nfe else None, typed_date=typed,
                 confirmed=confirmed, system=system, **kw)


def batch(*photos: Photo) -> Batch:
    return Batch(photos)


class TestOrderAndAdd:
    def test_keeps_photos_in_name_order_ignoring_case(self):
        b = batch(p("b.jpg"), p("C.jpg"), p("a.jpg"))
        assert [x.name for x in b.visible()] == ["a.jpg", "b.jpg", "C.jpg"]

    def test_added_photos_take_their_place_in_order(self):
        b = batch(p("a.jpg"), p("c.jpg"))
        b.add(p("b.jpg"))
        assert [x.name for x in b.visible()] == ["a.jpg", "b.jpg", "c.jpg"]

    def test_adding_an_existing_name_replaces_it(self):
        b = batch(p("a.jpg", nfe=1))
        b.add(p("a.jpg", nfe=2))
        assert len(b) == 1 and b.photo("a.jpg").nfe == 2


def test_all_photos_includes_the_discarded_ones():
    """What a reload must know about (#68); visible() leaves them out."""
    b = batch(p("a.jpg"), p("b.jpg", discarded=True))
    assert [x.name for x in b.all_photos()] == ["a.jpg", "b.jpg"]


class TestDrop:
    def test_drops_the_given_photos_and_keeps_the_rest_in_order(self):
        """A cancelled reload: photos whose file changed and were never read again leave the list (#67)."""
        b = batch(p("a.jpg"), p("b.jpg"), p("c.jpg"))
        b.drop({"b.jpg", "gone.jpg"})
        assert [x.name for x in b.visible()] == ["a.jpg", "c.jpg"]


class TestReloaded:
    """A reload works on copies of the photos (#47): what the user changed on screen meanwhile must survive it."""

    def test_an_unchanged_photo_keeps_the_object_on_screen_with_what_was_typed(self):
        on_screen = p("a.jpg", nfe=1)
        copy = p("a.jpg", nfe=1)
        on_screen.set_typed_date(D14)  # typed while the folder was being read
        photos = reloaded([on_screen], known=[copy], listed=["a.jpg"])
        assert photos == [on_screen] and photos[0] is on_screen

    def test_a_photo_being_read_again_stays_on_screen_until_it_arrives(self):
        """Its file changed: the open photo does not jump to the first one meanwhile (#59)."""
        on_screen = p("a.jpg", nfe=1)
        assert reloaded([on_screen], known=[], listed=["a.jpg"]) == [on_screen]

    def test_a_photo_gone_from_the_folder_is_dropped(self):
        assert reloaded([p("a.jpg"), p("b.jpg")], known=[p("b.jpg")], listed=["b.jpg"]) == [p("b.jpg")]

    def test_a_known_photo_not_on_screen_comes_from_the_saved_progress(self):
        """The first load: nothing is on screen yet."""
        saved = p("a.jpg", nfe=1, typed=D14)
        assert reloaded([], known=[saved], listed=["a.jpg"]) == [saved]

    def test_a_photo_whose_content_changed_takes_the_reloaded_one(self):
        on_screen = Photo("a.jpg", "old-hash", nfe=1)
        copy = Photo("a.jpg", "new-hash", nfe=2)
        assert reloaded([on_screen], known=[copy], listed=["a.jpg"])[0] is copy

    def test_a_photo_reconcile_unconfirmed_loses_the_confirmation_on_screen_too(self):
        """Its file was locked while hashed (antivirus, sync): reconcile kept it but asks to confirm it again."""
        on_screen = p("a.jpg", nfe=1, typed=D14, confirmed=True)
        copy = p("a.jpg", nfe=1, typed=D14, confirmed=False)
        photos = reloaded([on_screen], known=[copy], listed=["a.jpg"], confirmed_before={"a.jpg"})
        assert photos[0] is on_screen
        assert not on_screen.confirmed and on_screen.typed_date == D14

    def test_a_confirmation_given_during_the_reload_is_kept(self):
        """The copy was made before the user confirmed the photo: it is unconfirmed only because of that."""
        on_screen = p("a.jpg", nfe=1, typed=D14, confirmed=True)
        copy = p("a.jpg", nfe=1, typed=D14, confirmed=False)
        reloaded([on_screen], known=[copy], listed=["a.jpg"], confirmed_before=set())
        assert on_screen.confirmed

    def test_a_photo_discarded_during_the_read_stays_discarded(self):
        """#68: the copy made before the discard must not bring it back."""
        on_screen = p("a.jpg", nfe=1, discarded=True)
        photos = reloaded([on_screen], known=[p("a.jpg", nfe=1)], listed=["a.jpg"])
        assert photos[0] is on_screen and photos[0].discarded

    def test_a_discarded_photo_gone_from_the_folder_is_kept_discarded(self):
        """Its file went to descartadas/: kept as discarded, so a late read of it is ignored, not added back."""
        on_screen = p("a.jpg", nfe=1, discarded=True)
        assert reloaded([on_screen], known=[], listed=[]) == [on_screen]

    def test_another_file_under_a_discarded_name_comes_in(self):
        """A new photo dropped with the name of a discarded one is another file: it is reviewed (#75)."""
        on_screen = Photo("a.jpg", "old", nfe=1, discarded=True)
        new = Photo("a.jpg", "new", nfe=2)
        assert reloaded([on_screen], known=[new], listed=["a.jpg"]) == [new]


class TestIgnoresRead:
    """A read that arrives for a photo the user discarded meanwhile (#68, #75)."""

    def make(self) -> Batch:
        return batch(Photo("a.jpg", "h", nfe=1, discarded=True), Photo("b.jpg", "h2", nfe=2))

    def test_the_same_file_read_again_is_ignored(self):
        assert self.make().ignores_read(Photo("a.jpg", "h", nfe=1))

    def test_a_read_that_could_not_hash_the_moved_file_is_ignored(self):
        """The file went to descartadas/ before it was read: the read failed and has no hash."""
        assert self.make().ignores_read(Photo("a.jpg", ""))

    def test_another_file_under_the_same_name_is_not_ignored(self):
        assert not self.make().ignores_read(Photo("a.jpg", "other", nfe=3))

    @pytest.mark.parametrize("name", ["b.jpg", "new.jpg"])
    def test_a_photo_not_discarded_is_not_ignored(self, name):
        assert not self.make().ignores_read(Photo(name, "h2"))

    def test_known_can_be_any_iterable(self):
        on_screen = p("a.jpg", nfe=1)
        photos = reloaded([on_screen], known=(photo for photo in [p("a.jpg", nfe=1)]), listed=["a.jpg"])
        assert photos == [on_screen]

    def test_a_photo_saved_without_hash_takes_the_reloaded_one(self):
        """reconcile hashed it now and took its confirmation away: that rule must not be undone."""
        on_screen = Photo("a.jpg", "", nfe=1, confirmed=True)
        copy = Photo("a.jpg", "h", nfe=1)
        assert reloaded([on_screen], known=[copy], listed=["a.jpg"])[0] is copy


def test_rows_pair_each_visible_photo_with_its_status_in_order():
    b = batch(p("c.jpg", nfe=1), p("a.jpg", nfe=1), p("b.jpg"), p("d.jpg", nfe=2, discarded=True))
    assert [(photo.name, status) for photo, status in b.rows()] == [
        ("a.jpg", Status.DUPLICATE), ("b.jpg", Status.UNREAD), ("c.jpg", Status.DUPLICATE)]


def test_rows_of_a_chip_keep_only_its_photos():
    b = batch(p("a.jpg", nfe=1), p("b.jpg"), p("c.jpg", nfe=3, typed=D14), p("d.jpg", nfe=1))
    assert [photo.name for photo, _ in b.rows(Chip.ATTENTION)] == ["a.jpg", "b.jpg", "d.jpg"]
    assert [(photo.name, status) for photo, status in b.rows(Chip.TO_CHECK)] == [("c.jpg", Status.TO_CHECK)]
    assert len(b.rows(Chip.ALL)) == 4


class TestNeighbors:
    NAMES = [f"{n}.jpg" for n in "abcdefgh"]

    def test_the_closest_come_first_and_the_next_ones_before_the_previous(self):
        assert neighbors(self.NAMES, "d.jpg") == ["e.jpg", "c.jpg", "f.jpg", "b.jpg", "g.jpg"]

    def test_at_the_start_only_the_next_ones(self):
        assert neighbors(self.NAMES, "a.jpg") == ["b.jpg", "c.jpg", "d.jpg"]

    def test_at_the_end_only_the_previous_ones(self):
        assert neighbors(self.NAMES, "h.jpg") == ["g.jpg", "f.jpg"]

    def test_a_name_not_in_the_list_has_none(self):
        assert neighbors(self.NAMES, "z.jpg") == []


class TestStep:
    ALL = [f"{n}.jpg" for n in "abcdefgh"]

    def test_moves_inside_the_filtered_list(self):
        assert step_from(["b.jpg", "d.jpg", "f.jpg"], self.ALL, "d.jpg", 1) == "f.jpg"
        assert step_from(["b.jpg", "d.jpg", "f.jpg"], self.ALL, "d.jpg", -1) == "b.jpg"

    def test_stops_at_the_ends(self):
        assert step_from(["b.jpg", "d.jpg"], self.ALL, "d.jpg", 1) is None
        assert step_from(["b.jpg", "d.jpg"], self.ALL, "b.jpg", -1) is None

    def test_a_photo_that_left_the_filter_goes_on_from_where_it_was(self):
        """e.jpg got a date and left "Sem data": ↓ goes to the next one after it, not back to the top."""
        assert step_from(["b.jpg", "d.jpg", "f.jpg", "h.jpg"], self.ALL, "e.jpg", 1) == "f.jpg"
        assert step_from(["b.jpg", "d.jpg", "f.jpg", "h.jpg"], self.ALL, "e.jpg", -1) == "d.jpg"

    def test_without_an_open_photo_the_first_one(self):
        assert step_from(["b.jpg", "d.jpg"], self.ALL, None, 1) == "b.jpg"

    def test_an_empty_filter_has_nothing(self):
        assert step_from([], self.ALL, "a.jpg", 1) is None


class TestDuplicates:
    def test_same_invoice_on_two_photos(self):
        b = batch(p("a.jpg", 1), p("b.jpg", 1), p("c.jpg", 2), p("d.jpg"))
        assert b.duplicates() == {1: ["a.jpg", "b.jpg"]}
        assert b.status("a.jpg") is Status.DUPLICATE and b.status("c.jpg") is Status.NO_DATE

    def test_ends_when_one_is_discarded(self):
        b = batch(p("a.jpg", 1, D14), p("b.jpg", 1))
        b.discard("b.jpg")
        assert b.duplicates() == {} and b.status("a.jpg") is Status.TO_CHECK

    def test_ends_when_one_number_is_corrected(self):
        b = batch(p("a.jpg", 1), p("b.jpg", 1))
        b.photo("b.jpg").set_nfe(2)
        assert b.duplicates() == {}


class TestChips:
    def make(self) -> Batch:
        return batch(
            p("1.jpg"),                                  # unread
            p("2.jpg", 1), p("3.jpg", 1),                # duplicates
            p("4.jpg", 2),                               # no date
            p("5.jpg", 3, D14),                          # to check
            p("6.jpg", 4, D14, confirmed=True),          # ready
            p("7.jpg", 5, D14, confirmed=True, discarded=True),
        )

    def test_counts(self):
        assert self.make().counts() == {
            Chip.ALL: 6, Chip.ATTENTION: 3, Chip.NO_DATE: 1, Chip.TO_CHECK: 1, Chip.READY: 1,
        }

    @pytest.mark.parametrize(
        "chip, names",
        [
            (Chip.ALL, ["1.jpg", "2.jpg", "3.jpg", "4.jpg", "5.jpg", "6.jpg"]),
            (Chip.ATTENTION, ["1.jpg", "2.jpg", "3.jpg"]),
            (Chip.NO_DATE, ["4.jpg"]),
            (Chip.TO_CHECK, ["5.jpg"]),
            (Chip.READY, ["6.jpg"]),
        ],
    )
    def test_filters(self, chip, names):
        assert [x.name for x in self.make().filtered(chip)] == names

    def test_labels_are_in_portuguese(self):
        assert [c.label for c in Chip] == ["Todas", "Atenção", "Sem data", "A conferir", "Prontas"]


class TestDates:
    def test_batch_dates_are_unique_and_in_order(self):
        b = batch(p("a.jpg", 1, D15), p("b.jpg", 2, D13), p("c.jpg", 3, system_date=D14), p("d.jpg", 4, D15))
        assert b.batch_dates() == [D13, D14, D15]

    def test_discarded_photos_do_not_count(self):
        b = batch(p("a.jpg", 1, D15, discarded=True), p("b.jpg", 2, D13))
        assert b.batch_dates() == [D13]

    def test_apply_date_skips_photos_with_a_system_date(self):
        b = batch(p("a.jpg", 1), p("b.jpg", 2, system_date=D13), p("c.jpg", 3, D15, confirmed=True))
        assert b.apply_date(["a.jpg", "b.jpg", "c.jpg"], D14) == DateResult(changed=2, locked=1)
        assert [b.photo(n).date for n in ("a.jpg", "b.jpg", "c.jpg")] == [D14, D13, D14]
        assert not b.photo("c.jpg").confirmed

    def test_the_results_name_the_photos_that_changed(self):
        """After "Marcar conferidas" the confirmed ones leave the selection and those left out stay checked (#78)."""
        b = batch(p("a.jpg", 1), p("b.jpg", 2, system_date=D13), p("c.jpg", 3, D14), p("d.jpg", None, D14))
        assert b.apply_date(["a.jpg", "b.jpg"], D14).changed_names == ("a.jpg",)
        assert b.confirm_many(["a.jpg", "c.jpg", "d.jpg"]).changed_names == ("a.jpg", "c.jpg")

    def test_apply_date_skips_discarded_photos(self):
        b = batch(p("a.jpg", 1, discarded=True))
        assert b.apply_date(["a.jpg"], D14) == DateResult(changed=0, locked=0)

    def test_a_photo_that_already_has_the_date_is_neither_changed_nor_skipped(self):
        b = batch(p("a.jpg", 1, D14))
        assert b.apply_date(["a.jpg"], D14) == DateResult(changed=0, locked=0)


class TestConfirm:
    def test_confirms_a_complete_photo(self):
        b = batch(p("a.jpg", 1, D14))
        b.confirm("a.jpg")
        assert b.status("a.jpg") is Status.READY

    @pytest.mark.parametrize("photo, field", [(p("a.jpg", None, D14), "nfe"), (p("a.jpg", 1), "date")])
    def test_a_missing_field_is_reported(self, photo, field):
        b = batch(photo)
        with pytest.raises(MissingField) as error:
            b.confirm("a.jpg")
        assert error.value.field == field and not b.photo("a.jpg").confirmed

    def test_a_duplicate_cannot_be_confirmed_until_resolved(self):
        b = batch(p("a.jpg", 1, D14), p("b.jpg", 1, D14))
        with pytest.raises(DuplicateUnresolved):
            b.confirm("a.jpg")
        b.discard("b.jpg")
        assert b.status("a.jpg") is Status.TO_CHECK
        b.confirm("a.jpg")
        assert b.status("a.jpg") is Status.READY

    def test_a_confirmation_given_before_the_duplicate_appeared_is_kept(self):
        b = batch(p("a.jpg", 1, D14, confirmed=True))
        b.add(p("b.jpg", 1, D14))
        b.discard("b.jpg")
        assert b.status("a.jpg") is Status.READY

    def test_confirm_many_skips_duplicates(self):
        b = batch(p("a.jpg", 1, D14), p("b.jpg", 1, D14), p("c.jpg", 2, D14))
        assert b.confirm_many(["a.jpg", "b.jpg", "c.jpg"]) == ConfirmResult(confirmed=1, incomplete=0, duplicates=2)
        assert [b.photo(n).confirmed for n in ("a.jpg", "b.jpg", "c.jpg")] == [False, False, True]

    def test_confirm_many_counts_only_the_photos_it_changed(self):
        """Photos already ready are neither confirmed again nor counted as left out (#51)."""
        ready = [p(f"r{i}.jpg", 10 + i, D14, confirmed=True) for i in range(8)]
        b = batch(*ready, p("a.jpg", 1, D14), p("b.jpg", 2, D14))
        assert b.confirm_many([x.name for x in b.visible()]) == ConfirmResult(confirmed=2, incomplete=0, duplicates=0)

    def test_confirm_many_confirms_only_the_complete_ones(self):
        b = batch(p("a.jpg", 1, D14), p("b.jpg", 2), p("c.jpg", None, D14), p("d.jpg", 4, system_date=D13))
        assert b.confirm_many(["a.jpg", "b.jpg", "c.jpg", "d.jpg"]) == ConfirmResult(
            confirmed=2, incomplete=2, duplicates=0)
        assert [b.photo(n).confirmed for n in ("a.jpg", "b.jpg", "c.jpg", "d.jpg")] == [True, False, False, True]


class TestNextPending:
    def make(self) -> Batch:
        return batch(p("a.jpg", 1, D14), p("b.jpg", 2, D14, confirmed=True), p("c.jpg", 3, D14, discarded=True),
                     p("d.jpg", 4), p("e.jpg", 5, D14, confirmed=True))

    def test_skips_ready_and_discarded_photos(self):
        assert self.make().next_pending("a.jpg") == "d.jpg"

    def test_wraps_around(self):
        assert self.make().next_pending("d.jpg") == "a.jpg"

    def test_after_discarding_the_current_photo_it_goes_on_from_there(self):
        b = batch(p("a.jpg", 1), p("b.jpg", 2), p("c.jpg", 3), p("d.jpg", 4))
        b.discard("c.jpg")
        assert b.next_pending("c.jpg") == "d.jpg"

    def test_after_keeping_a_duplicate_it_goes_on_from_the_discarded_one(self):
        b = batch(p("a.jpg", 9), p("b.jpg", 1), p("c.jpg", 1), p("d.jpg", 4))
        b.keep("b.jpg", "c.jpg")
        assert b.next_pending("c.jpg") == "d.jpg"

    def test_from_no_selection_starts_at_the_top(self):
        assert self.make().next_pending(None) == "a.jpg"

    def test_the_current_photo_counts_when_it_is_the_only_one_left(self):
        b = self.make()
        b.confirm("a.jpg")
        b.photo("d.jpg").set_typed_date(D14)
        b.confirm("d.jpg")
        assert b.next_pending("d.jpg") is None
        b.photo("d.jpg").set_typed_date(D15)
        assert b.next_pending("d.jpg") == "d.jpg"

    def test_follows_the_filtered_list_first(self):
        """R16: the next one in the list on screen. With "A conferir", a photo with no date comes after."""
        b = batch(p("a.jpg", 1, D14), p("b.jpg", 2), p("c.jpg", 3, D14), p("d.jpg", 4, D14))
        assert b.next_pending("a.jpg", shown=["a.jpg", "c.jpg", "d.jpg"]) == "c.jpg"

    def test_a_photo_that_left_the_filter_goes_on_from_its_place(self):
        """Confirmed, it left "A conferir": the next one is the one after it in the filter, not the first."""
        b = batch(p("a.jpg", 1, D14), p("b.jpg", 2, D14), p("c.jpg", 3, D14))
        b.confirm("b.jpg")
        assert b.next_pending("b.jpg", shown=["a.jpg", "c.jpg"]) == "c.jpg"

    def test_the_filtered_list_wraps_around(self):
        b = batch(p("a.jpg", 1, D14), p("b.jpg", 2), p("c.jpg", 3, D14))
        assert b.next_pending("c.jpg", shown=["a.jpg", "c.jpg"]) == "a.jpg"

    def test_with_none_left_in_the_filter_the_whole_list_is_searched(self):
        b = batch(p("a.jpg", 1, D14), p("b.jpg", 2), p("c.jpg", 3, D14))
        b.confirm("a.jpg")
        b.confirm("c.jpg")
        assert b.next_pending("c.jpg", shown=["a.jpg", "c.jpg"]) == "b.jpg"


class TestResolveDuplicates:
    def test_keep_discards_the_other_and_takes_its_date(self):
        b = batch(p("a.jpg", 1), p("b.jpg", 1, D14))
        b.keep("a.jpg", "b.jpg")
        assert b.photo("b.jpg").discarded and b.photo("a.jpg").date == D14
        assert b.status("a.jpg") is Status.TO_CHECK

    def test_the_kept_photo_must_be_confirmed_again(self):
        b = batch(p("a.jpg", 1, D14, confirmed=True), p("b.jpg", 1, D14, confirmed=True))
        b.keep("a.jpg", "b.jpg")
        assert b.status("a.jpg") is Status.TO_CHECK

    def test_keep_does_not_overwrite_a_date_already_set(self):
        b = batch(p("a.jpg", 1, D13), p("b.jpg", 1, D14))
        b.keep("a.jpg", "b.jpg")
        assert b.photo("a.jpg").date == D13

    def test_keep_takes_the_portal_lookup_of_the_other_when_it_has_none(self):
        b = batch(p("a.jpg", 1), p("b.jpg", 1, system_date=D13))
        b.keep("a.jpg", "b.jpg")
        assert b.photo("a.jpg").date == D13 and b.photo("a.jpg").date_locked

    def test_keep_does_not_replace_its_own_portal_lookup(self):
        b = batch(p("a.jpg", 1, system_date=D14), p("b.jpg", 1, system_date=D13))
        b.keep("a.jpg", "b.jpg")
        assert b.photo("a.jpg").date == D14

    def test_keep_does_not_touch_a_system_date(self):
        b = batch(p("a.jpg", 1, system_date=D13), p("b.jpg", 1, D14))
        b.keep("a.jpg", "b.jpg")
        assert b.photo("a.jpg").date == D13

    def test_duplicate_of_a_photo_without_a_duplicate_is_none(self):
        b = batch(p("a.jpg", 1), p("b.jpg", 2), p("c.jpg"))
        assert b.duplicate_of("a.jpg") is None
        assert b.duplicate_of("c.jpg") is None

    def test_duplicate_of_is_the_other_photo_with_the_same_number(self):
        b = batch(p("a.jpg", 1), p("b.jpg", 2), p("c.jpg", 1))
        assert b.duplicate_of("a.jpg") == "c.jpg"
        assert b.duplicate_of("c.jpg") == "a.jpg"

    def test_duplicate_of_with_three_photos_is_the_first_of_the_others(self):
        b = batch(p("a.jpg", 1), p("b.jpg", 1), p("c.jpg", 1))
        assert b.duplicate_of("b.jpg") == "a.jpg"
        assert b.duplicate_of("a.jpg") == "b.jpg"

    def test_duplicate_of_skips_discarded_photos(self):
        b = batch(p("a.jpg", 1, discarded=True), p("b.jpg", 1), p("c.jpg", 1))
        assert b.duplicate_of("b.jpg") == "c.jpg"
        b.discard("c.jpg")
        assert b.duplicate_of("b.jpg") is None

    def test_after_keeping_one_of_three_the_last_pair_is_still_a_duplicate(self):
        b = batch(p("a.jpg", 1), p("b.jpg", 1), p("c.jpg", 1))
        b.keep("b.jpg", "a.jpg")
        assert b.duplicate_of("b.jpg") == "c.jpg"

    def test_wrong_number_clears_only_that_photo(self):
        b = batch(p("a.jpg", 1, D14), p("b.jpg", 1, D14))
        b.wrong_number("b.jpg")
        assert b.photo("a.jpg").nfe == 1 and b.status("b.jpg") is Status.UNREAD
        assert b.duplicates() == {}


def test_summary_of_ready_photos():
    b = batch(p("a.jpg", 1, D15, confirmed=True), p("b.jpg", 2, D14, confirmed=True),
              p("c.jpg", 3, D15, confirmed=True), p("d.jpg", 4), p("e.jpg", 5, discarded=True))
    summary = b.summary()
    assert (summary.ready, summary.ready_dates, summary.pending) == (3, [D14, D15], 1)
