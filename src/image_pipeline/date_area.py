"""Locates the date box from the labels printed on every stub.

"DATA DO RECEBIMENTO" sits at the start of the date box and "IDENTIFICAÇÃO E ASSINATURA DO RECEBEDOR"
right after its end. With a QR the box is looked for in the receipt area (`date_area`); without one, in the
whole upright photo (`date_area_in_photo`). When it is not found the panel says so (R10). Reading takes 1 to
3 s per photo, so this runs outside the batch, only where the date box is shown.
"""

import logging
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

import cv2
import numpy as np
import pytesseract

from config import TESSERACT_PATH

pytesseract.pytesseract.tesseract_cmd = TESSERACT_PATH

logger = logging.getLogger(__name__)

SCALES = (3, 4)  # the receipt area is small
# The whole photo is already at screen size, and the worker is shared with the open photo: at 2x a pass
# took seconds.
PHOTO_SCALES = (1,)
# Read on blurred photos as "DATE" and "RECESMENTS" (0.75 alike); a 3-letter scribble read as "daa" in a
# signature passed for DATA (#57). A 4-letter word as alike as "DATE" ("MATA", "DADA") only counts as DATA with
# RECEBIMENTO next to it.
MIN_RATIO = 0.75
MIN_LETTERS = 4

# Pixel distances in the receipt area, measured on the local test photos.
START_MARGIN = 15  # before "DATA"
RECEBIMENTO_AFTER_START = 90
IDENTIFICACAO_AFTER_START = 300
END_MARGIN = 5  # before "IDENTIFICAÇÃO"
DEFAULT_WIDTH = 300
MIN_WIDTH = 60
# IDENTIFICAÇÃO sits this many DATA→RECEBIMENTO gaps after DATA (2.7 to 3.1 on the test photos).
IDENTIFICACAO_GAPS = 2.9
# The DATA→RECEBIMENTO gap in the receipt area: 59 to 98 px on the test photos. Outside it, one of the two
# was misread, and the end is not estimated from them.
MIN_GAP, MAX_GAP = 40, 130
# Labels on one line in the whole photo: their tops differ by at most this much of the DATA→IDENTIFICAÇÃO
# width (about 8° of tilt). "DATA DA EMISSÃO" of an invoice still attached to the stub is on another line.
LINE_TOLERANCE = 0.15
# The box in the whole photo, in units of the DATA→IDENTIFICAÇÃO width (measured on the photo without QR).
PHOTO_BEFORE = 0.07  # before DATA
PHOTO_AFTER = 0.02  # before IDENTIFICAÇÃO
PHOTO_ABOVE = 0.1  # above the labels
PHOTO_BELOW = 0.6  # down to the line under the handwritten date

DATA, RECEBIMENTO, IDENTIFICACAO = "DATA", "RECEBIMENTO", "IDENTIFICACAO"
_LABELS = (DATA, RECEBIMENTO, IDENTIFICACAO)
_TESSERACT_ERRORS = (pytesseract.TesseractNotFoundError, pytesseract.TesseractError)


@dataclass(frozen=True)
class DateArea:
    image: np.ndarray
    anchored: bool  # False when the box was not found: image is what was searched
    # Columns of the date box in the receipt area, kept in the review progress so the slow label search
    # does not run again when the photo is reopened; None when not anchored or found in the whole photo.
    bounds: tuple[int, int] | None = None


def _normalize(word: str) -> str:
    ascii_only = unicodedata.normalize("NFKD", word).encode("ascii", "ignore").decode()
    return ascii_only.upper().strip(" .,:;")


def _label_of(word: str) -> str | None:
    text = _normalize(word)
    if len(text) < MIN_LETTERS:
        return None
    for label in _LABELS:
        if SequenceMatcher(None, text, label).ratio() >= MIN_RATIO:
            return label
    return None


def _passes(gray: np.ndarray, scales: tuple[int, ...]):
    for scale in scales:
        big = gray if scale == 1 else cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        yield scale, big
        yield scale, cv2.adaptiveThreshold(big, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 41, 12)


@dataclass(frozen=True)
class _Word:
    left: int
    top: int
    exact: bool  # read as the label itself, not only alike


def _find_labels(image: np.ndarray, scales: tuple[int, ...]) -> dict[str, _Word]:
    """Each label read and where, from the first pass that read it."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    found: dict[str, _Word] = {}
    for scale, big in _passes(gray, scales):
        data = pytesseract.image_to_data(big, config="--psm 11", output_type=pytesseract.Output.DICT)
        for word, left, top in zip(data["text"], data["left"], data["top"]):
            label = _label_of(word)
            if label and label not in found:
                found[label] = _Word(round(left / scale), round(top / scale), _normalize(word) == label)
        if DATA in found and IDENTIFICACAO in found:
            break
    return found


def _estimated_identificacao(data: float, recebimento: float) -> float:
    return data + IDENTIFICACAO_GAPS * (recebimento - data)


def _area_columns(found: dict[str, _Word]) -> tuple[dict[str, int], bool]:
    """The labels to trust in the receipt area, and whether DATA and RECEBIMENTO are at a plausible gap."""
    xs = {label: word.left for label, word in found.items()}
    paired = DATA in xs and RECEBIMENTO in xs and MIN_GAP <= xs[RECEBIMENTO] - xs[DATA] <= MAX_GAP
    if DATA in found and not found[DATA].exact and not paired:
        del xs[DATA]
    return xs, paired


def _bounds(xs: dict[str, int], width: int, paired: bool) -> tuple[int, int]:
    if DATA in xs:
        start = xs[DATA] - START_MARGIN
    elif RECEBIMENTO in xs:
        start = xs[RECEBIMENTO] - RECEBIMENTO_AFTER_START
    else:
        start = xs[IDENTIFICACAO] - IDENTIFICACAO_AFTER_START
    end = start + DEFAULT_WIDTH
    identificacao = xs.get(IDENTIFICACAO)
    if identificacao is None and paired:
        identificacao = round(_estimated_identificacao(xs[DATA], xs[RECEBIMENTO]))
    if identificacao is not None and identificacao - END_MARGIN >= start + MIN_WIDTH:
        end = identificacao - END_MARGIN
    return max(0, start), min(width, end)


def date_area(area: np.ndarray) -> DateArea:
    """The date box in the receipt area straightened from the QR."""
    try:
        found = _find_labels(area, SCALES)
    except _TESSERACT_ERRORS as error:
        logger.warning("Date box not located, Tesseract unavailable: %s", error)
        return DateArea(area, anchored=False)
    xs, paired = _area_columns(found)
    if not xs:
        return DateArea(area, anchored=False)
    start, end = _bounds(xs, area.shape[1], paired)
    if end - start < MIN_WIDTH:
        return DateArea(area, anchored=False)
    return DateArea(area[:, start:end], anchored=True, bounds=(start, end))


def _photo_labels(found: dict[str, _Word]) -> dict[str, _Word]:
    """A word only like DATA counts with RECEBIMENTO to its right (on its line, checked with the others)."""
    words = dict(found)
    data, recebimento = words.get(DATA), words.get(RECEBIMENTO)
    if data is not None and not data.exact and (recebimento is None or recebimento.left <= data.left):
        del words[DATA]
    return words


def _columns(words: dict[str, _Word]) -> tuple[float, float] | None:
    """Where DATA and IDENTIFICAÇÃO are, from at least two labels: one alone gives no size for the box."""
    lefts: list[float | None] = [
        words[label].left if label in words else None for label in (DATA, RECEBIMENTO, IDENTIFICACAO)
    ]
    data, recebimento, identificacao = lefts
    if identificacao is None and data is not None and recebimento is not None and recebimento > data:
        identificacao = _estimated_identificacao(data, recebimento)
    if data is None and recebimento is not None and identificacao is not None and identificacao > recebimento:
        data = recebimento - (identificacao - recebimento) / (IDENTIFICACAO_GAPS - 1)
    if data is None or identificacao is None:
        return None
    return data, identificacao


def date_area_in_photo(photo: np.ndarray) -> DateArea:
    """The date box in the whole upright photo, for a photo whose QR was not read (R10)."""
    try:
        found = _find_labels(photo, PHOTO_SCALES)
    except _TESSERACT_ERRORS as error:
        logger.warning("Date box not located, Tesseract unavailable: %s", error)
        return DateArea(photo, anchored=False)
    words = _photo_labels(found)
    columns = _columns(words)
    if columns is None:
        return DateArea(photo, anchored=False)
    data, identificacao = columns
    width = identificacao - data
    if width < MIN_WIDTH:  # out of order or too close: not the stub's labels
        return DateArea(photo, anchored=False)
    tops = [word.top for word in words.values()]
    if max(tops) - min(tops) > LINE_TOLERANCE * width:  # not one line: not the stub's labels
        return DateArea(photo, anchored=False)
    top = next(words[label].top for label in _LABELS if label in words)
    height, photo_width = photo.shape[:2]
    y0, y1 = max(0, round(top - PHOTO_ABOVE * width)), min(height, round(top + PHOTO_BELOW * width))
    x0, x1 = max(0, round(data - PHOTO_BEFORE * width)), min(photo_width, round(identificacao - PHOTO_AFTER * width))
    return DateArea(photo[y0:y1, x0:x1], anchored=True)
