import cv2
import customtkinter as ctk
import numpy as np
from PIL import Image

from ui import theme

_RESIZE_DELAY_MS = 60  # a window being dragged sends many resizes: the image is fitted once it settles


def fit_size(image: tuple[int, int], box: tuple[int, int]) -> tuple[int, int]:
    """The largest (width, height) with the image's proportion that fits the box, enlarging small images too
    (the date box is shown enlarged). Never empty: a box not laid out yet gives 1 × 1."""
    (iw, ih), (bw, bh) = image, box
    if min(iw, ih, bw, bh) <= 0:
        return 1, 1
    scale = min(bw / iw, bh / ih)
    return max(round(iw * scale), 1), max(round(ih * scale), 1)


class ImageView(ctk.CTkFrame):
    """Shows an OpenCV image (BGR) fitted to its size, or a text in its place."""

    def __init__(self, parent, bg: str, **options):
        super().__init__(parent, fg_color=bg, **options)
        self._pil: Image.Image | None = None
        self._job: str | None = None
        # CTkLabel(image=None) leaves the Tk label pointing at the image just dropped, and its next change fails
        # with 'image "pyimageN" doesn't exist': "no image" is a transparent pixel instead, and the image on
        # screen is kept referenced while shown.
        blank = Image.new("RGBA", (1, 1), (0, 0, 0, 0))
        self._blank = ctk.CTkImage(light_image=blank, dark_image=blank, size=(1, 1))
        self._shown = self._blank
        self._label = ctk.CTkLabel(
            self, text="", image=self._blank, fg_color=bg, text_color=theme.TEXT_MUTED,
            font=theme.font(theme.FONT_SIZE_BODY),
        )
        self._label.place(relx=0.5, rely=0.5, anchor="center")
        self.bind("<Configure>", lambda _event: self._schedule_fit())

    def set_image(self, image: np.ndarray | None) -> None:
        self._pil = None if image is None else Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
        self._fit()

    def set_text(self, text: str, color: str = theme.TEXT_MUTED) -> None:
        self._pil = None
        self._show(self._blank, text=text, text_color=color)

    def _show(self, image: ctk.CTkImage, **options) -> None:
        self._shown = image
        self._label.configure(image=image, **options)

    def _schedule_fit(self) -> None:
        if self._job is not None:
            self.after_cancel(self._job)
        self._job = self.after(_RESIZE_DELAY_MS, self._fit)

    def _fit(self) -> None:
        self._job = None
        if self._pil is None:
            return
        # winfo sizes are physical pixels; CTkImage takes logical ones and applies the Windows zoom itself.
        scaling = ctk.ScalingTracker.get_widget_scaling(self)
        box = (round(self.winfo_width() / scaling) - 8, round(self.winfo_height() / scaling) - 8)
        size = fit_size(self._pil.size, box)
        self._show(ctk.CTkImage(light_image=self._pil, dark_image=self._pil, size=size), text="")

    def destroy(self) -> None:
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None
        super().destroy()
