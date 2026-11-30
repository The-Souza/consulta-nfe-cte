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
PHOTO_SCALES = (1, 2)  # the whole photo is already at screen size
# Read on blurred photos as "DATE" and "RECESMENTS" (0.75 alike); a 3-letter scribble read as "daa" in a
# signature passed for DATA (#57).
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


def _find_labels(image: np.ndarray, scales: tuple[int, ...]) -> dict[str, tuple[int, int]]:
    """Each label read and its (left, top) in the image, from the first pass that read it."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    found: dict[str, tuple[int, int]] = {}
    for scale, big in _passes(gray, scales):
        data = pytesseract.image_to_data(big, config="--psm 11", output_type=pytesseract.Output.DICT)
        for word, left, top in zip(data["text"], data["left"], data["top"]):
            label = _label_of(word)
            if label and label not in found:
                found[label] = (round(left / scale), round(top / scale))
        if DATA in found and IDENTIFICACAO in found:
            break
    return found


def _estimated_identificacao(xs: dict[str, float]) -> float | None:
    data, recebimento = xs.get(DATA), xs.get(RECEBIMENTO)
    if data is None or recebimento is None or recebimento <= data:
        return None
    return data + IDENTIFICACAO_GAPS * (recebimento - data)


def _bounds(xs: dict[str, float], width: int) -> tuple[int, int]:
    if DATA in xs:
        start = xs[DATA] - START_MARGIN
    elif RECEBIMENTO in xs:
        start = xs[RECEBIMENTO] - RECEBIMENTO_AFTER_START
    else:
        start = xs[IDENTIFICACAO] - IDENTIFICACAO_AFTER_START
    end = start + DEFAULT_WIDTH
    identificacao = xs.get(IDENTIFICACAO)
    if identificacao is None:
        identificacao = _estimated_identificacao(xs)
    if identificacao is not None and round(identificacao) - END_MARGIN >= start + MIN_WIDTH:
        end = round(identificacao) - END_MARGIN
    return max(0, start), min(width, end)


def date_area(area: np.ndarray) -> DateArea:
    """The date box in the receipt area straightened from the QR."""
    try:
        found = _find_labels(area, SCALES)
    except _TESSERACT_ERRORS as error:
        logger.warning("Date box not located, Tesseract unavailable: %s", error)
        return DateArea(area, anchored=False)
    if not found:
        return DateArea(area, anchored=False)
    start, end = _bounds({label: x for label, (x, _) in found.items()}, area.shape[1])
    if end - start < MIN_WIDTH:
        return DateArea(area, anchored=False)
    return DateArea(area[:, start:end], anchored=True, bounds=(start, end))


def _columns(xs: dict[str, float]) -> tuple[float, float] | None:
    """Where DATA and IDENTIFICAÇÃO are, from at least two labels: one alone gives no size for the box."""
    data, recebimento, identificacao = xs.get(DATA), xs.get(RECEBIMENTO), xs.get(IDENTIFICACAO)
    if identificacao is None:
        identificacao = _estimated_identificacao(xs)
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
    columns = _columns({label: x for label, (x, _) in found.items()})
    if columns is None:
        return DateArea(photo, anchored=False)
    data, identificacao = columns
    width = identificacao - data
    if width < MIN_WIDTH:  # out of order or too close: not the stub's labels
        return DateArea(photo, anchored=False)
    top = next(found[label][1] for label in _LABELS if label in found)
    height, photo_width = photo.shape[:2]
    y0, y1 = max(0, round(top - PHOTO_ABOVE * width)), min(height, round(top + PHOTO_BELOW * width))
    x0, x1 = max(0, round(data - PHOTO_BEFORE * width)), min(photo_width, round(identificacao - PHOTO_AFTER * width))
    return DateArea(photo[y0:y1, x0:x1], anchored=True)
