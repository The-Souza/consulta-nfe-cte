from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

from conference.export import MAX_SIDE, ExportFailed, export_image


def photo(path: Path, width: int, height: int, orientation: int | None = None) -> Path:
    """A photo with no QR, so the upright one is the photo itself, turned by its EXIF tag if it has one."""
    # A plain gradient: noise would keep the QR reader busy for seconds
    row = np.linspace(0, 255, width, dtype=np.uint8)
    pixels = np.repeat(np.tile(row, (height, 1))[:, :, None], 3, axis=2)
    image = Image.fromarray(pixels)
    if orientation is None:
        image.save(path, "JPEG")
    else:
        exif = Image.Exif()
        exif[0x0112] = orientation
        image.save(path, "JPEG", exif=exif)
    return path


def size_of(path: Path) -> tuple[int, int]:
    with Image.open(path) as image:
        assert image.format == "JPEG"
        return image.size


@pytest.fixture
def out(tmp_path) -> Path:
    folder = tmp_path / "temp"
    folder.mkdir()
    return folder


def test_a_large_photo_gets_its_longer_side_at_the_limit(tmp_path, out):
    exported = export_image(photo(tmp_path / "a.jpeg", 3000, 1500), out)
    assert size_of(exported) == (MAX_SIDE, 1000)


def test_a_small_photo_keeps_its_size(tmp_path, out):
    assert size_of(export_image(photo(tmp_path / "a.jpg", 800, 600), out)) == (800, 600)


def test_the_exif_turn_is_applied(tmp_path, out):
    # 6: the camera was turned, the viewer shows it rotated 90° clockwise
    assert size_of(export_image(photo(tmp_path / "a.jpg", 1200, 600, orientation=6), out)) == (600, 1200)


def test_a_png_goes_as_jpeg(tmp_path, out):
    path = tmp_path / "captura.png"
    Image.fromarray(np.zeros((400, 300, 3), dtype=np.uint8)).save(path)
    exported = export_image(path, out)
    assert exported.suffix == ".jpg" and size_of(exported) == (300, 400)


def test_written_in_the_given_folder_and_the_photo_is_untouched(tmp_path, out):
    source = photo(tmp_path / "WhatsApp Image (1).jpeg", 900, 700)
    before = source.read_bytes()
    exported = export_image(source, out)
    assert exported.parent == out
    assert source.read_bytes() == before


def test_a_name_with_accents(tmp_path, out):
    assert size_of(export_image(photo(tmp_path / "canhoto série.jpg", 500, 400), out)) == (500, 400)


def test_two_photos_with_the_same_name_do_not_overwrite(tmp_path, out):
    first = export_image(photo(tmp_path / "a.jpg", 500, 400), out)
    second = export_image(photo(tmp_path / "a.png", 300, 200), out)
    assert first != second and size_of(first) == (500, 400) and size_of(second) == (300, 200)


def test_an_opencv_failure_is_an_export_failure(tmp_path, out, monkeypatch):
    def broken(*_args, **_kwargs):
        raise cv2.error("encoder")

    monkeypatch.setattr("conference.export.cv2.imencode", broken)
    with pytest.raises(ExportFailed):
        export_image(photo(tmp_path / "a.jpg", 500, 400), out)


def test_a_photo_that_does_not_open(tmp_path, out):
    broken = tmp_path / "a.jpg"
    broken.write_bytes(b"not an image")
    with pytest.raises(ExportFailed):
        export_image(broken, out)


def test_the_quality_keeps_it_light(tmp_path, out):
    # A flat 2000 px photo at quality 85 is far below what the old flow sent as it came (~200–400 KB)
    path = tmp_path / "a.jpg"
    cv2.imwrite(str(path), np.full((1500, 2000, 3), 200, dtype=np.uint8))
    assert export_image(path, out).stat().st_size < 100_000
