from datetime import date
from pathlib import Path

import pytest

from conference.folders import WorkFolder, snapshot
from conference.send import Outcome


@pytest.fixture
def work(tmp_path) -> WorkFolder:
    (tmp_path / "Canhotos").mkdir()
    folder = WorkFolder(tmp_path / "Canhotos")
    folder.ensure()
    return folder


def put(folder, name: str, content: bytes = b"photo"):
    path = folder / name
    path.write_bytes(content)
    return path


class TestPickedFolder:
    """The picked folder is where the photos are (D2): a folder that already has them shows them at once."""

    def test_the_photos_are_read_from_the_picked_folder_itself(self, tmp_path):
        put(tmp_path, "a.jpg")
        work = WorkFolder(tmp_path)
        assert work.inputs_dir == tmp_path
        assert [p.name for p in work.inputs()] == ["a.jpg"]

    def test_an_old_entrada_folder_is_just_a_folder_with_photos(self, tmp_path):
        """Picked once by whoever used the alphas: its photos and saved progress are read where they are."""
        entrada = tmp_path / "Canhotos" / "entrada"
        entrada.mkdir(parents=True)
        put(entrada, "a.jpg")
        assert [p.name for p in WorkFolder(entrada).inputs()] == ["a.jpg"]


class TestSnapshot:
    def test_the_same_files_give_the_same_snapshot(self, work):
        files = [put(work.inputs_dir, "a.jpg"), put(work.inputs_dir, "b.jpg")]
        assert snapshot(files) == snapshot(files)
        assert set(snapshot(files)) == {"a.jpg", "b.jpg"}

    def test_a_new_file_changes_it(self, work):
        before = snapshot([put(work.inputs_dir, "a.jpg")])
        after = snapshot([work.inputs_dir / "a.jpg", put(work.inputs_dir, "b.jpg")])
        assert before != after

    def test_a_changed_file_changes_it(self, work):
        path = put(work.inputs_dir, "a.jpg")
        before = snapshot([path])
        path.write_bytes(b"another photo")
        assert snapshot([path]) != before

    def test_a_file_gone_since_the_listing_is_left_out(self, work):
        assert snapshot([put(work.inputs_dir, "a.jpg"), work.inputs_dir / "gone.jpg"]).keys() == {"a.jpg"}


class TestEnsure:
    def test_creates_the_discarded_folder_inside_and_no_entrada(self, tmp_path):
        work = WorkFolder(tmp_path / "Canhotos")
        work.ensure()
        assert work.discarded_dir == tmp_path / "Canhotos" / "descartadas" and work.discarded_dir.is_dir()
        assert not (tmp_path / "Canhotos" / "entrada").exists()

    def test_running_again_keeps_what_is_there(self, work):
        put(work.inputs_dir, "a.jpg")
        work.ensure()
        assert (work.inputs_dir / "a.jpg").exists()


class TestInputs:
    def test_lists_photos_in_name_order_ignoring_case(self, work):
        for name in ("b.jpeg", "C.PNG", "a.JPG"):
            put(work.inputs_dir, name)
        assert [p.name for p in work.inputs()] == ["a.JPG", "b.jpeg", "C.PNG"]

    def test_skips_other_files_and_subfolders(self, work):
        put(work.inputs_dir, "a.jpg")
        put(work.inputs_dir, ".conferencia.json", b"{}")
        put(work.inputs_dir, "notes.txt")
        (work.inputs_dir / "old.jpg").mkdir()
        (work.inputs_dir / "renomeadas").mkdir()
        put(work.inputs_dir / "renomeadas", "1.jpg")
        assert [p.name for p in work.inputs()] == ["a.jpg"]

    def test_a_discarded_photo_leaves_the_list(self, work):
        put(work.inputs_dir, "a.jpg")
        put(work.inputs_dir, "b.jpg")
        work.discard("b.jpg")
        assert [p.name for p in work.inputs()] == ["a.jpg"]

    def test_a_missing_folder_has_no_photos(self, tmp_path):
        assert WorkFolder(tmp_path / "missing").inputs() == []


class TestCopyIn:
    def test_copies_and_keeps_the_original(self, work, tmp_path):
        source = put(tmp_path, "WhatsApp Image.jpeg", b"original")
        copied = work.copy_in([source])
        assert copied == [work.inputs_dir / "WhatsApp Image.jpeg"]
        assert copied[0].read_bytes() == b"original" and source.read_bytes() == b"original"

    def test_never_overwrites_a_photo_with_the_same_name(self, work, tmp_path):
        put(work.inputs_dir, "a.jpg", b"already here")
        copied = work.copy_in([put(tmp_path, "a.jpg", b"new")])
        assert copied == [work.inputs_dir / "a (2).jpg"]
        assert (work.inputs_dir / "a.jpg").read_bytes() == b"already here"

    def test_a_photo_already_in_the_work_folder_is_not_copied_again(self, work):
        inside = put(work.inputs_dir, "a.jpg")
        assert work.copy_in([inside]) == []
        assert [p.name for p in work.inputs()] == ["a.jpg"]

    def test_copies_several_in_order(self, work, tmp_path):
        sources = [put(tmp_path, name) for name in ("b.jpg", "a.jpg")]
        assert [p.name for p in work.copy_in(sources)] == ["b.jpg", "a.jpg"]


class TestDiscard:
    def test_moves_the_photo_to_the_discarded_folder(self, work):
        put(work.inputs_dir, "a.jpg", b"blurry")
        moved = work.discard("a.jpg")
        assert moved == work.discarded_dir / "a.jpg" and moved.read_bytes() == b"blurry"
        assert not (work.inputs_dir / "a.jpg").exists()

    def test_never_overwrites_a_discarded_photo(self, work):
        put(work.discarded_dir, "a.jpg", b"older")
        put(work.inputs_dir, "a.jpg", b"newer")
        assert work.discard("a.jpg") == work.discarded_dir / "a (2).jpg"
        assert (work.discarded_dir / "a.jpg").read_bytes() == b"older"

    def test_a_missing_photo_raises(self, work):
        with pytest.raises(FileNotFoundError):
            work.discard("gone.jpg")


D14, D15 = date(2026, 11, 14), date(2026, 11, 15)


def exported(tmp_path, content: bytes = b"upright") -> Path:
    """The image the send step made, outside the work folder (D1)."""
    folder = tmp_path / "temp"
    folder.mkdir(exist_ok=True)
    return put(folder, "export.jpg", content)


class TestFileAway:
    def test_sent_image_and_original_go_to_dated_folders(self, work, tmp_path):
        put(work.inputs_dir, "WhatsApp (1).jpeg", b"original")
        image = work.file_away(Outcome.SENT, D14, 4406821, exported(tmp_path), "WhatsApp (1).jpeg")
        assert image == work.root / "enviados" / "2026-11-14" / "4406821.jpg"
        assert image.read_bytes() == b"upright"
        original = work.root / "originais" / "2026-11-14" / "4406821__WhatsApp (1).jpeg"
        assert original.read_bytes() == b"original"
        assert not (work.inputs_dir / "WhatsApp (1).jpeg").exists()

    def test_approved_goes_to_its_own_folder(self, work, tmp_path):
        put(work.inputs_dir, "a.jpg")
        image = work.file_away(Outcome.APPROVED, D15, 7, exported(tmp_path), "a.jpg")
        assert image == work.root / "ja-aprovadas" / "2026-11-15" / "7.jpg"
        assert (work.root / "originais" / "2026-11-15" / "7__a.jpg").exists()

    def test_never_overwrites_an_image_or_an_original(self, work, tmp_path):
        (work.root / "enviados" / "2026-11-14").mkdir(parents=True)
        put(work.root / "enviados" / "2026-11-14", "7.jpg", b"first")
        (work.root / "originais" / "2026-11-14").mkdir(parents=True)
        put(work.root / "originais" / "2026-11-14", "7__a.jpg", b"first original")
        put(work.inputs_dir, "a.jpg", b"second original")
        image = work.file_away(Outcome.SENT, D14, 7, exported(tmp_path, b"second"), "a.jpg")
        assert image.name == "7 (2).jpg" and image.read_bytes() == b"second"
        assert (work.root / "enviados" / "2026-11-14" / "7.jpg").read_bytes() == b"first"
        assert (work.root / "originais" / "2026-11-14" / "7__a (2).jpg").read_bytes() == b"second original"
        assert (work.root / "originais" / "2026-11-14" / "7__a.jpg").read_bytes() == b"first original"

    @pytest.mark.parametrize("outcome", [o for o in Outcome if not o.moves])
    def test_the_other_outcomes_are_never_filed(self, work, tmp_path, outcome):
        put(work.inputs_dir, "a.jpg")
        with pytest.raises(ValueError):
            work.file_away(outcome, D14, 7, exported(tmp_path), "a.jpg")
        assert (work.inputs_dir / "a.jpg").exists()

    def test_a_photo_already_gone_files_nothing(self, work, tmp_path):
        image = exported(tmp_path)
        with pytest.raises(FileNotFoundError):
            work.file_away(Outcome.SENT, D14, 7, image, "gone.jpg")
        assert image.exists()
        assert not (work.root / "enviados").exists() and not (work.root / "originais").exists()

    def test_a_copy_cut_halfway_leaves_nothing(self, work, tmp_path, monkeypatch):
        # The temp folder on another disk, which fills up in the middle of the copy
        put(work.inputs_dir, "a.jpg", b"original")

        def copy_halfway(_source, target):
            Path(target).write_bytes(b"half")
            raise OSError("disk full")

        monkeypatch.setattr("conference.folders.shutil.copyfile", copy_halfway)
        with pytest.raises(OSError):
            work.file_away(Outcome.SENT, D14, 7, exported(tmp_path), "a.jpg")
        assert (work.inputs_dir / "a.jpg").read_bytes() == b"original"
        assert work.sent_index() == {} and not (work.root / "enviados" / "2026-11-14").exists()

    def test_a_photo_that_cannot_leave_takes_its_copy_back(self, work, tmp_path, monkeypatch):
        # Open in another program: the photo stays, and no image is filed for it
        put(work.inputs_dir, "a.jpg", b"original")

        def locked(self, _target):
            raise PermissionError(f"{self.name} is open in another program")

        monkeypatch.setattr(Path, "rename", locked)
        with pytest.raises(OSError):
            work.file_away(Outcome.SENT, D14, 7, exported(tmp_path), "a.jpg")
        assert (work.inputs_dir / "a.jpg").read_bytes() == b"original"
        assert work.sent_index() == {} and not (work.root / "enviados" / "2026-11-14").exists()

    def test_a_cleanup_keeps_the_other_images_of_the_day(self, work, tmp_path, monkeypatch):
        (work.root / "enviados" / "2026-11-14").mkdir(parents=True)
        put(work.root / "enviados" / "2026-11-14", "6.jpg", b"sent before")
        put(work.inputs_dir, "a.jpg")
        monkeypatch.setattr(Path, "rename", lambda *_: (_ for _ in ()).throw(PermissionError("open")))
        with pytest.raises(OSError):
            work.file_away(Outcome.SENT, D14, 7, exported(tmp_path), "a.jpg")
        assert work.sent_index() == {6: D14}

    def test_the_sent_folders_are_not_listed_as_photos(self, work, tmp_path):
        put(work.inputs_dir, "a.jpg")
        put(work.inputs_dir, "b.jpg")
        work.file_away(Outcome.SENT, D14, 7, exported(tmp_path), "a.jpg")
        assert [p.name for p in work.inputs()] == ["b.jpg"]


class TestSentIndex:
    def test_empty_without_the_folders(self, work):
        assert work.sent_index() == {}

    def test_finds_sent_and_approved_invoices_with_the_folder_date(self, work, tmp_path):
        put(work.inputs_dir, "a.jpg")
        put(work.inputs_dir, "b.jpg")
        work.file_away(Outcome.SENT, D14, 7, exported(tmp_path), "a.jpg")
        work.file_away(Outcome.APPROVED, D15, 8, exported(tmp_path), "b.jpg")
        assert work.sent_index() == {7: D14, 8: D15}

    def test_a_suffixed_copy_counts_and_the_latest_date_wins(self, work):
        for day, name in (("2026-11-14", "7.jpg"), ("2026-11-15", "7 (2).jpg")):
            (work.root / "enviados" / day).mkdir(parents=True)
            put(work.root / "enviados" / day, name)
        assert work.sent_index() == {7: D15}

    def test_ignores_what_it_does_not_understand(self, work):
        (work.root / "enviados" / "antigos").mkdir(parents=True)
        put(work.root / "enviados" / "antigos", "7.jpg")
        (work.root / "enviados" / "2026-11-14").mkdir()
        put(work.root / "enviados" / "2026-11-14", "notas.txt")
        put(work.root / "enviados" / "2026-11-14", "foto.jpg")
        put(work.root / "enviados", "solto.jpg")
        for name in ("20261114", "2026-W46-6"):  # dates to fromisoformat, never written by the app
            (work.root / "enviados" / name).mkdir()
            put(work.root / "enviados" / name, "8.jpg")
        assert work.sent_index() == {}
