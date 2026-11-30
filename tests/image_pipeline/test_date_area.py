import numpy as np
import pytesseract
import pytest

from image_pipeline import date_area as module
from image_pipeline.date_area import date_area, date_area_in_photo

AREA_W, AREA_H = 1200, 216
PHOTO_W, PHOTO_H = 1600, 900


def make_area() -> np.ndarray:
    """A receipt area whose columns are all different, so a crop can be told apart by its pixels."""
    cols = (np.arange(AREA_W) % 251).astype(np.uint8)
    return np.repeat(np.tile(cols, (AREA_H, 1))[:, :, None], 3, axis=2)


def make_photo() -> np.ndarray:
    """A whole photo whose pixels differ along both axes, so a crop can be told apart in both directions."""
    rows, cols = np.mgrid[0:PHOTO_H, 0:PHOTO_W]
    plane = ((rows * 7 + cols) % 251).astype(np.uint8)
    return np.repeat(plane[:, :, None], 3, axis=2)


class FakeTesseract:
    """Stands in for pytesseract.image_to_data: returns the given words at positions of the original image
    (x, or (x, y)), scaled to the upscaled image it receives."""

    def __init__(self, words: dict, error: Exception | None = None, width: int = AREA_W):
        self.words, self.error, self.width, self.calls = words, error, width, 0

    def __call__(self, image, **_kwargs):
        self.calls += 1
        if self.error:
            raise self.error
        scale = image.shape[1] / self.width
        points = [place if isinstance(place, tuple) else (place, 0) for place in self.words.values()]
        return {
            "text": list(self.words),
            "left": [round(x * scale) for x, _ in points],
            "top": [round(y * scale) for _, y in points],
        }


@pytest.fixture
def tesseract(monkeypatch):
    def install(words: dict, error: Exception | None = None, width: int = AREA_W) -> FakeTesseract:
        fake = FakeTesseract(words, error, width)
        monkeypatch.setattr(module.pytesseract, "image_to_data", fake)
        return fake

    return install


def assert_crop(result, start: int, end: int):
    area = make_area()
    assert result.anchored
    assert result.bounds == (start, end)  # saved in the progress, so the crop is not searched again
    assert result.image.shape == (AREA_H, end - start, 3)
    assert np.array_equal(result.image, area[:, start:end])


class TestAnchored:
    def test_crops_from_data_to_identificacao(self, tesseract):
        tesseract({"DATA": 400, "IDENTIFICAÇÃO": 650})
        assert_crop(date_area(make_area()), 400 - 15, 650 - 5)

    def test_falls_back_to_recebimento_for_the_start(self, tesseract):
        tesseract({"RECEBIMENTO": 480, "IDENTIFICAÇÃO": 650})
        assert_crop(date_area(make_area()), 480 - 90, 650 - 5)

    def test_falls_back_to_identificacao_for_the_start(self, tesseract):
        tesseract({"IDENTIFICAÇÃO": 650})
        assert_crop(date_area(make_area()), 650 - 300, 650 - 5)

    def test_without_identificacao_uses_the_default_width(self, tesseract):
        tesseract({"DATA": 400})
        assert_crop(date_area(make_area()), 385, 385 + 300)

    def test_without_identificacao_the_end_follows_data_and_recebimento(self, tesseract):
        """IDENTIFICAÇÃO sits about 2.9 DATA→RECEBIMENTO gaps after DATA on the test photos (#57: photo 15)."""
        tesseract({"DATA": 400, "RECEBIMENTO": 470})
        assert_crop(date_area(make_area()), 385, round(400 + 2.9 * 70) - 5)

    def test_recebimento_before_data_keeps_the_default_width(self, tesseract):
        tesseract({"DATA": 400, "RECEBIMENTO": 380})
        assert_crop(date_area(make_area()), 385, 385 + 300)

    def test_data_too_far_from_recebimento_keeps_the_default_width(self, tesseract):
        """The DATA→RECEBIMENTO gap is 59 to 98 px on the test photos: a far one would stretch the box over the
        signature, and the box is saved in the progress."""
        tesseract({"DATA": 50, "RECEBIMENTO": 400})
        assert_crop(date_area(make_area()), 35, 35 + 300)

    def test_an_end_too_close_to_the_start_is_ignored(self, tesseract):
        tesseract({"DATA": 400, "IDENTIFICACAO": 420})
        assert_crop(date_area(make_area()), 385, 385 + 300)

    def test_crop_is_kept_inside_the_area(self, tesseract):
        tesseract({"DATA": 5})
        assert_crop(date_area(make_area()), 0, 5 - 15 + 300)

    def test_crop_does_not_pass_the_right_edge(self, tesseract):
        tesseract({"DATA": 1100})
        assert_crop(date_area(make_area()), 1085, AREA_W)

    @pytest.mark.parametrize("words", [{"IDENTIFICACAO": 3}, {"DATA": AREA_W + 40}])
    def test_a_crop_with_no_room_gives_the_whole_area(self, tesseract, words):
        tesseract(words)
        result = date_area(make_area())
        assert not result.anchored
        assert np.array_equal(result.image, make_area())


class TestWordMatching:
    @pytest.mark.parametrize("word", ["data", "DATA:", "Data"])
    def test_ignores_case_and_punctuation(self, tesseract, word):
        tesseract({word: 400, "IDENTIFICACAO": 650})
        assert_crop(date_area(make_area()), 385, 645)

    def test_accepts_one_wrong_letter_in_a_long_word(self, tesseract):
        tesseract({"RECEBIMENT0": 480, "IDENTIFICAÇAO": 650})
        assert_crop(date_area(make_area()), 390, 645)

    def test_accepts_words_three_quarters_alike(self, tesseract):
        """Read on a real photo (#57: photo 15) as 'DATE DO RECESMENTS'."""
        tesseract({"DATE": 259, "RECESMENTS": 326})
        assert_crop(date_area(make_area()), 244, round(259 + 2.9 * 67) - 5)

    def test_recebedor_is_not_recebimento(self, tesseract):
        tesseract({"RECEBEDOR": 480})
        result = date_area(make_area())
        assert not result.anchored

    def test_a_word_only_like_data_needs_recebimento_next_to_it(self, tesseract):
        """'MATA', 'DADA' or a scribble are as alike as 'DATE': alone, they do not start the box."""
        tesseract({"DADA": 400, "IDENTIFICACAO": 650})
        assert_crop(date_area(make_area()), 650 - 300, 650 - 5)

    def test_a_word_only_like_data_far_from_recebimento_is_ignored(self, tesseract):
        tesseract({"DADA": 50, "RECEBIMENTO": 400})
        assert_crop(date_area(make_area()), 400 - 90, 400 - 90 + 300)

    def test_a_three_letter_word_is_not_a_label(self, tesseract):
        """A scribble read as 'daa' in the signature put the box at the far right of a blurred photo (#57)."""
        tesseract({"‘daa": 994})
        assert not date_area(make_area()).anchored

    @pytest.mark.parametrize("word", ["", "DA", "  "])
    def test_ignores_empty_and_short_words(self, tesseract, word):
        tesseract({word: 400})
        assert not date_area(make_area()).anchored


class TestFallback:
    def test_no_word_gives_the_whole_area(self, tesseract):
        tesseract({"RECEBEMOS": 100, "PRODUTOS": 300})
        result = date_area(make_area())
        assert not result.anchored
        assert result.bounds is None
        assert np.array_equal(result.image, make_area())

    @pytest.mark.parametrize(
        "error", [pytesseract.TesseractNotFoundError(), pytesseract.TesseractError(1, "failed")]
    )
    def test_tesseract_missing_or_failing_gives_the_whole_area(self, tesseract, error):
        tesseract({}, error=error)
        result = date_area(make_area())
        assert not result.anchored
        assert np.array_equal(result.image, make_area())


class TestPasses:
    def test_stops_once_both_labels_are_found(self, tesseract):
        fake = tesseract({"DATA": 400, "IDENTIFICACAO": 650})
        date_area(make_area())
        assert fake.calls == 1

    def test_tries_every_pass_when_a_label_is_missing(self, tesseract):
        fake = tesseract({"DATA": 400})
        date_area(make_area())
        assert fake.calls == 4


def photo_box(data_x: float, ident_x: float, top: int) -> tuple[int, int, int, int]:
    """The box the whole-photo search cuts, in units of the DATA→IDENTIFICAÇÃO width: a bit before DATA to just
    before IDENTIFICAÇÃO, from a little above the labels to the line under the handwritten date."""
    width = ident_x - data_x
    return (round(top - 0.1 * width), round(top + 0.6 * width),
            round(data_x - 0.07 * width), round(ident_x - 0.02 * width))


class TestPhotoWithoutQr:
    """Without a QR there is no receipt area: the labels are looked for in the whole upright photo (R10)."""

    def assert_photo_crop(self, result, box):
        y0, y1, x0, x1 = box
        assert result.anchored
        assert result.bounds is None  # only receipt-area columns are kept in the progress
        assert np.array_equal(result.image, make_photo()[y0:y1, x0:x1])

    def test_crops_the_box_below_the_labels(self, tesseract):
        """Positions read on the real photo without QR (#57: photo 14)."""
        tesseract({"DATA": (112, 527), "RECEBIMENTO": (198, 525), "IDENTIFICAGAO": (364, 520)}, width=PHOTO_W)
        self.assert_photo_crop(date_area_in_photo(make_photo()), photo_box(112, 364, 527))

    def test_without_identificacao_the_width_follows_data_and_recebimento(self, tesseract):
        tesseract({"DATA": (112, 527), "RECEBIMENTO": (198, 525)}, width=PHOTO_W)
        self.assert_photo_crop(date_area_in_photo(make_photo()), photo_box(112, 112 + 2.9 * 86, 527))

    def test_without_data_the_start_follows_recebimento_and_identificacao(self, tesseract):
        tesseract({"RECEBIMENTO": (198, 525), "IDENTIFICACAO": (364, 520)}, width=PHOTO_W)
        self.assert_photo_crop(date_area_in_photo(make_photo()), photo_box(198 - 166 / 1.9, 364, 525))

    @pytest.mark.parametrize("words", [
        {"DATA": (112, 527)},  # one label gives no size for the box
        {"DATA": (364, 527), "IDENTIFICACAO": (112, 520)},  # out of order: not the stub's labels
        {"DATA": (112, 527), "IDENTIFICACAO": (140, 520)},  # too close for a date box
        {"RECEBEMOS": (115, 487), "PRODUTOS": (266, 487)},
        # Another line, as "DATA DA EMISSÃO" of an invoice still attached to the stub
        {"DATA": (112, 200), "IDENTIFICACAO": (364, 520)},
        {"DATA": (112, 527), "RECEBIMENTO": (198, 525), "IDENTIFICACAO": (364, 300)},
        # A word only like DATA needs RECEBIMENTO next to it
        {"DADA": (112, 527), "IDENTIFICACAO": (364, 520)},
        {"DADA": (112, 527), "RECEBIMENTO": (198, 300)},
    ])
    def test_labels_that_give_no_box_mean_not_found(self, tesseract, words):
        tesseract(words, width=PHOTO_W)
        result = date_area_in_photo(make_photo())
        assert not result.anchored and result.bounds is None

    def test_a_word_only_like_data_with_recebimento_on_its_line_starts_the_box(self, tesseract):
        tesseract({"DATE": (112, 527), "RECEBIMENTO": (198, 525)}, width=PHOTO_W)
        self.assert_photo_crop(date_area_in_photo(make_photo()), photo_box(112, 112 + 2.9 * 86, 527))

    def test_a_slightly_tilted_stub_still_counts_as_one_line(self, tesseract):
        tesseract({"DATA": (112, 540), "IDENTIFICACAO": (364, 510)}, width=PHOTO_W)
        self.assert_photo_crop(date_area_in_photo(make_photo()), photo_box(112, 364, 540))

    def test_the_box_is_kept_inside_the_photo(self, tesseract):
        tesseract({"DATA": (10, 5), "IDENTIFICACAO": (300, 5)}, width=PHOTO_W)
        y0, y1, x0, x1 = photo_box(10, 300, 5)
        self.assert_photo_crop(date_area_in_photo(make_photo()), (max(0, y0), y1, max(0, x0), x1))

    @pytest.mark.parametrize(
        "error", [pytesseract.TesseractNotFoundError(), pytesseract.TesseractError(1, "failed")]
    )
    def test_tesseract_missing_or_failing_means_not_found(self, tesseract, error):
        tesseract({}, error=error, width=PHOTO_W)
        assert not date_area_in_photo(make_photo()).anchored

    def test_stops_once_both_labels_are_found(self, tesseract):
        fake = tesseract({"DATA": (112, 527), "IDENTIFICACAO": (364, 520)}, width=PHOTO_W)
        date_area_in_photo(make_photo())
        assert fake.calls == 1

    def test_reads_the_photo_only_at_its_own_size(self, tesseract):
        """Two passes at most: the worker is shared with the open photo, and at 2x a pass took seconds."""
        fake = tesseract({"DATA": (112, 527)}, width=PHOTO_W)
        date_area_in_photo(make_photo())
        assert fake.calls == 2
