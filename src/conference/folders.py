"""The work folder of the review: the folder the photos are in, picked by the user (D2). Discarded photos go to
descartadas/ inside it, and sent ones to enviados/, ja-aprovadas/ and originais/ by delivery date (Etapa 7, D2):
the listing enters none of them.

Nothing is ever deleted or overwritten: photos are copied in and moved out.
"""

import re
import shutil
from collections.abc import Iterable
from datetime import date
from pathlib import Path

from conference.send import Outcome
from utils.files import free_path

DISCARDED_FOLDER = "descartadas"
SENT_FOLDER = "enviados"
APPROVED_FOLDER = "ja-aprovadas"
ORIGINALS_FOLDER = "originais"
PHOTO_EXTENSIONS = (".jpg", ".jpeg", ".png")
_DAY_FOLDER = re.compile(r"\d{4}-\d{2}-\d{2}")
_FILED_NAME = re.compile(r"(\d+)(?: \(\d+\))?\.jpg", re.IGNORECASE)  # 4406821.jpg, or 4406821 (2).jpg


def snapshot(paths: Iterable[Path]) -> dict[str, tuple[int, int]]:
    """Name → (size, modification time) of each photo: a cheap way to tell whether the folder changed
    without hashing every file. A file gone since the listing is left out."""
    result = {}
    for path in paths:
        try:
            stat = path.stat()
        except OSError:
            continue
        result[path.name] = (stat.st_size, stat.st_mtime_ns)
    return result


class WorkFolder:
    def __init__(self, root: Path):
        self.root = root
        self.inputs_dir = root  # where the photos are: the picked folder itself
        self.discarded_dir = root / DISCARDED_FOLDER
        self.sent_dir = root / SENT_FOLDER
        self.approved_dir = root / APPROVED_FOLDER
        self.originals_dir = root / ORIGINALS_FOLDER

    def ensure(self) -> None:
        """Creates the subfolder that is missing."""
        self.discarded_dir.mkdir(parents=True, exist_ok=True)

    def inputs(self) -> list[Path]:
        """The photos in the folder, without subfolders, in name order ignoring case."""
        if not self.inputs_dir.is_dir():
            return []
        photos = [p for p in self.inputs_dir.iterdir() if p.is_file() and p.suffix.lower() in PHOTO_EXTENSIONS]
        return sorted(photos, key=lambda p: p.name.casefold())

    def copy_in(self, sources: Iterable[Path]) -> list[Path]:
        """Copies photos into the folder (the originals stay where they were) and returns the new paths.

        A photo already in the folder is skipped instead of being copied next to itself.
        """
        copied = []
        for source in sources:
            if source.parent.resolve() == self.inputs_dir.resolve():
                continue
            target = free_path(self.inputs_dir / source.name)
            shutil.copy2(source, target)
            copied.append(target)
        return copied

    def discard(self, name: str) -> Path:
        """Moves a photo to descartadas/ and returns where it went."""
        source = self.inputs_dir / name
        if not source.is_file():
            raise FileNotFoundError(source)
        self.discarded_dir.mkdir(parents=True, exist_ok=True)
        target = free_path(self.discarded_dir / name)
        shutil.move(str(source), str(target))
        return target

    def file_away(self, outcome: Outcome, day: date, nfe: int, image: Path, name: str) -> Path:
        """After the portal answered (R5): the image made for the send goes to enviados/ or ja-aprovadas/ under
        the delivery date as `<nfe>.jpg`, and the photo as it came to originais/ as `<nfe>__<name>`. Returns
        where the image went. Only the outcomes that leave the folder are filed (D2).

        All or nothing, and the person's photo never has to come back: the image is copied first (a copy cut
        halfway is removed: it is the app's own file), then the photo is renamed into originais/, inside the same
        folder and so on the same disk, which happens whole or not at all. If the photo cannot leave (open in
        another program), the copy is removed. `image` itself stays for the caller's temporary folder."""
        if not outcome.moves:
            raise ValueError(f"{outcome.name} stays in the work folder")
        source = self.inputs_dir / name
        if not source.is_file():
            raise FileNotFoundError(source)
        folder = self.sent_dir if outcome is Outcome.SENT else self.approved_dir
        filed = _copy_into(image, folder / day.isoformat() / f"{nfe}.jpg")
        try:
            _rename_into(source, self.originals_dir / day.isoformat() / f"{nfe}__{name}")
        except OSError:
            _remove(filed)
            raise
        return filed

    def sent_index(self) -> dict[int, date]:
        """Invoice → date of its folder, for the ones already in enviados/ or ja-aprovadas/ (R2). A folder that
        is not a date and a file that is not `<nfe>.jpg` are left out; the latest date wins."""
        index: dict[int, date] = {}
        for folder in (self.sent_dir, self.approved_dir):
            if not folder.is_dir():
                continue
            for day_dir in folder.iterdir():
                # Only the AAAA-MM-DD the app writes: fromisoformat alone also takes 20261114 and 2026-W46-6
                if not _DAY_FOLDER.fullmatch(day_dir.name) or not day_dir.is_dir():
                    continue
                try:
                    day = date.fromisoformat(day_dir.name)
                except ValueError:
                    continue
                for path in day_dir.iterdir():
                    match = _FILED_NAME.fullmatch(path.name)
                    if match and path.is_file():
                        nfe = int(match.group(1))
                        index[nfe] = max(day, index.get(nfe, day))
        return index


def _copy_into(source: Path, target: Path) -> Path:
    """Copies `source` to `target`, creating its folder and never overwriting (`name (2).ext`). A copy that
    fails leaves nothing behind."""
    target.parent.mkdir(parents=True, exist_ok=True)
    target = free_path(target)
    try:
        shutil.copyfile(source, target)
    except OSError:
        _remove(target)
        raise
    return target


def _rename_into(source: Path, target: Path) -> Path:
    """Renames `source` to `target` on the same disk, creating its folder and never overwriting."""
    target.parent.mkdir(parents=True, exist_ok=True)
    target = free_path(target)
    source.rename(target)
    return target


def _remove(path: Path) -> None:
    """Removes a file the app wrote, and its dated folder once empty."""
    path.unlink(missing_ok=True)
    try:
        path.parent.rmdir()
    except OSError:
        pass  # other files are in it
