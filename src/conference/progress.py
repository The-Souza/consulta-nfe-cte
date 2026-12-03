"""The review progress in .conferencia.json in the work folder, so closing and reopening the app resumes the review.

Only data is kept, never images: the crops are rebuilt when a photo is opened. A missing, broken or
other-version file never stops the screen: the photos are simply read again.
"""

import ctypes
import hashlib
import json
import logging
import os
import sys
from collections.abc import Iterable
from datetime import date, datetime
from pathlib import Path

from conference.photo import LastSend, Photo, SystemInfo

logger = logging.getLogger(__name__)

FILE_NAME = ".conferencia.json"
VERSION = 1
_HIDDEN = 0x2  # FILE_ATTRIBUTE_HIDDEN
_CHUNK = 1 << 20


def file_hash(path: Path) -> str:
    """SHA-1 of the content: a photo whose bytes changed is read again."""
    digest = hashlib.sha1()
    with path.open("rb") as file:
        while chunk := file.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _to_json(photo: Photo) -> dict:
    system = photo.system
    return {
        "file_hash": photo.file_hash,
        "nfe": photo.nfe,
        "nfe_source": photo.nfe_source,
        "rotation": photo.rotation,
        "typed_date": _iso(photo.typed_date),
        "confirmed": photo.confirmed,
        "system": None if system is None else {
            "state": system.state,
            "delivery": _iso(system.delivery),
            "checked_at": system.checked_at.isoformat(),
            "status": system.status,
        },
        "date_box": list(photo.date_box) if photo.date_box is not None else None,
        "sharpness": photo.sharpness,
        "last_send": None if photo.last_send is None else {
            "outcome": photo.last_send.outcome,
            "detail": photo.last_send.detail,
            "at": photo.last_send.at.isoformat(),
        },
    }


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value is not None else None


def _from_json(name: str, entry: dict) -> Photo:
    raw_system = entry["system"]
    system = None if raw_system is None else SystemInfo(
        state=raw_system["state"],
        delivery=_date(raw_system["delivery"]),
        checked_at=datetime.fromisoformat(raw_system["checked_at"]),
        status=raw_system["status"],
    )
    box = entry["date_box"]
    raw_send = entry.get("last_send")  # new in alpha.7, without a new VERSION: alpha.6 files have none
    last_send = None if raw_send is None else LastSend(
        outcome=raw_send["outcome"],
        detail=raw_send["detail"],
        at=datetime.fromisoformat(raw_send["at"]),
    )
    return Photo(
        name=name,
        file_hash=entry["file_hash"],
        nfe=entry["nfe"],
        nfe_source=entry["nfe_source"],
        rotation=entry["rotation"],
        typed_date=_date(entry["typed_date"]),
        confirmed=entry["confirmed"],
        system=system,
        date_box=(box[0], box[1]) if box is not None else None,
        sharpness=entry["sharpness"],
        last_send=last_send,
    )


def load(folder: Path) -> dict[str, Photo]:
    """The saved photos by name. Anything unusable counts as no progress; a broken entry is skipped."""
    path = folder / FILE_NAME
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("Could not read %s; the photos are read again", path, exc_info=True)
        return {}
    if not isinstance(data, dict) or data.get("version") != VERSION or not isinstance(data.get("photos"), dict):
        logger.warning("Ignoring %s: not a version %s progress file", path, VERSION)
        return {}
    photos = {}
    for name, entry in data["photos"].items():
        try:
            photos[name] = _from_json(name, entry)
        except (KeyError, TypeError, ValueError, IndexError):
            logger.warning("Ignoring the saved progress of %s in %s", name, path, exc_info=True)
    return photos


def _hide(path: Path) -> None:
    # Replacing a hidden file drops the attribute, so it is set again on every save.
    if sys.platform == "win32" and not ctypes.windll.kernel32.SetFileAttributesW(str(path), _HIDDEN):
        logger.debug("Could not hide %s", path)


def save(folder: Path, photos: Iterable[Photo]) -> None:
    """Writes the progress in one step: a failure halfway leaves the previous file and no temporary."""
    path = folder / FILE_NAME
    partial = path.with_name(path.name + ".tmp")
    data = {"version": VERSION, "photos": {p.name: _to_json(p) for p in photos if not p.discarded}}
    try:
        with partial.open("w", encoding="utf-8") as file:
            file.write(json.dumps(data, ensure_ascii=False, indent=1))
            file.flush()
            # Without it, a power cut right after the swap can leave an empty file in place of the progress.
            os.fsync(file.fileno())
        os.replace(partial, path)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    _hide(path)


def _typed_by_user(photo: Photo) -> bool:
    return photo.nfe_source == "typed" or photo.typed_date is not None or photo.confirmed


def reconcile(saved: dict[str, Photo], files: Iterable[Path]) -> tuple[list[Photo], list[Path]]:
    """Splits the photos in the work folder into those whose saved progress still holds (same content) and those to
    read again (new or changed). Saved photos no longer in the folder are dropped.

    Two saved photos keep their review although their content cannot be matched, because reading them again
    would throw away the typed number, date and confirmation:
    - one that cannot be hashed now (held by an antivirus or a sync client): checked again on the next open;
    - one saved without a hash (its first hash failed) that the user already worked on: it gets its hash now.

    Their confirmation is always asked again (one Enter): the image may have been replaced (a held file may be
    the new one being written), and a photo is never left ready to send without being seen. The photos given
    are updated in place, so the caller passes copies of anything still on screen.

    One removed after the listing goes to reading, where it is reported on its own.
    """
    reuse, read = [], []
    for path in files:
        photo = saved.get(path.name)
        if photo is None:
            read.append(path)
            continue
        try:
            current = file_hash(path)
        except FileNotFoundError:
            read.append(path)
            continue
        except OSError as error:
            logger.warning("Could not check %s; its saved review is kept: %s", path.name, error)
            current = None
        if current == photo.file_hash:
            reuse.append(photo)
            continue
        if current is not None and (photo.file_hash or not _typed_by_user(photo)):
            read.append(path)  # changed, or never worked on
            continue
        if current is not None:
            photo.file_hash = current
        photo.confirmed = False
        reuse.append(photo)
    return reuse, read
