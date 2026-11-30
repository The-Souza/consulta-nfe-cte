"""The work folder of the review: the folder the photos are in, picked by the user (D2). Discarded photos go to
descartadas/ inside it, which the listing does not enter.

Nothing is ever deleted or overwritten: photos are copied in and moved out.
"""

import shutil
from collections.abc import Iterable
from pathlib import Path

from utils.files import free_path

DISCARDED_FOLDER = "descartadas"
PHOTO_EXTENSIONS = (".jpg", ".jpeg", ".png")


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
