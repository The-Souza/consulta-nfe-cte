"""The image that goes to the portal (D1 of Etapa 7): the whole photo in the right position, as the review
showed it, never the strip; reduced and saved as JPEG so it stays light."""

from pathlib import Path

import cv2
import numpy as np

from image_pipeline.pipeline import process
from utils.files import free_path

MAX_SIDE = 2000
QUALITY = 85


class ExportFailed(Exception):
    """The photo could not be opened or written: it is not sent and stays in the work folder."""


def export_image(path: Path, folder: Path) -> Path:
    """Writes `<stem>.jpg` in `folder` (a temporary one, outside the work folder) and returns it. The photo is
    turned the same way the review turned it: by the QR, or by its EXIF tag when there is no QR."""
    result = process(path, use_ocr=False)
    if result.upright is None:
        raise ExportFailed(result.error or "A foto não abriu.")
    try:
        ok, encoded = cv2.imencode(".jpg", _reduced(result.upright), [cv2.IMWRITE_JPEG_QUALITY, QUALITY])
    except cv2.error as error:  # one odd photo must not stop the whole send
        raise ExportFailed(f"Não foi possível gravar a imagem: {error}") from error
    if not ok:
        raise ExportFailed("Não foi possível gravar a imagem.")
    target = free_path(folder / f"{path.stem}.jpg")  # a.jpg and a.png share the name
    try:
        encoded.tofile(str(target))  # cv2.imwrite fails on Windows paths with accents
    except OSError as error:
        raise ExportFailed(f"Não foi possível gravar a imagem: {error}") from error
    return target


def _reduced(image: np.ndarray) -> np.ndarray:
    height, width = image.shape[:2]
    longer = max(height, width)
    if longer <= MAX_SIDE:
        return image
    scale = MAX_SIDE / longer
    return cv2.resize(image, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_AREA)
