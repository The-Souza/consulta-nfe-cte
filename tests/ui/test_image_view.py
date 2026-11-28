import pytest

from ui.widgets.image_view import fit_size


@pytest.mark.parametrize(("image", "box", "size"), [
    ((800, 400), (400, 400), (400, 200)),  # wide: limited by the width
    ((400, 800), (400, 400), (200, 400)),  # tall: limited by the height
    ((100, 50), (400, 400), (400, 200)),   # small: enlarged to fill (the date box is shown enlarged)
    ((100, 50), (0, 400), (1, 1)),         # box not laid out yet
])
def test_fit_keeps_the_proportion_inside_the_box(image, box, size):
    assert fit_size(image, box) == size


def test_fit_never_returns_an_empty_size():
    assert fit_size((1000, 1), (300, 300)) == (300, 1)
