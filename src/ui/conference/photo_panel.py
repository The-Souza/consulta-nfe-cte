from typing import Callable

import customtkinter as ctk

from conference.labels import crop_label, status_tone
from conference.photo import Status
from ui import theme
from ui.icons import get_icon
from ui.widgets.image_view import ImageView
from ui.workers.images import Prepared

_DATE_BOX_WIDTH = 236
_DATE_BOX_HEIGHT = 104
_EMPTY = "Selecione uma foto na lista."
_LOADING = "Preparando a foto…"
_NO_DATE_BOX = "Sem QR: confira a data na foto acima."
_OVERLAY = theme.TITLEBAR  # the dark pill over the image, as in the design


def _nav_button(parent, icon: str, command: Callable[[], None]) -> ctk.CTkButton:
    return ctk.CTkButton(
        parent, text="", image=get_icon(icon, 14, theme.TEXT), width=30, height=30, corner_radius=6,
        fg_color=theme.TRANSPARENT, hover_color=theme.SURFACE_2, border_width=1, border_color=theme.BORDER_INPUT,
        command=command,
    )


class PhotoPanel(ctk.CTkFrame):
    """The open photo (R9, R10): its invoice and status, the straightened strip or the whole photo with
    "Ver original", and the date box enlarged. The fields come in the next step (6d-2b)."""

    def __init__(self, parent, on_previous: Callable[[], None], on_next: Callable[[], None]):
        super().__init__(
            parent, fg_color=theme.SURFACE, border_color=theme.BORDER, border_width=1, corner_radius=theme.RADIUS_CARD,
        )
        self._prepared: Prepared | None = None
        self._original = False
        self._header: tuple | None = None  # what the header shows now
        inner = ctk.CTkFrame(self, fg_color=theme.TRANSPARENT)
        inner.pack(fill="both", expand=True, padx=theme.SPACE_LG, pady=14)
        self._build_header(inner, on_previous, on_next)
        self._build_preview(inner)
        self._build_date(inner)
        self.clear()

    def _build_header(self, parent, on_previous, on_next) -> None:
        row = ctk.CTkFrame(parent, fg_color=theme.TRANSPARENT)
        row.pack(fill="x")
        _nav_button(row, "chevron-down", on_next).pack(side="right")
        _nav_button(row, "chevron-up", on_previous).pack(side="right", padx=(0, 6))
        self._position = ctk.CTkLabel(row, text="", text_color=theme.TEXT_MUTED, font=theme.font(theme.FONT_SIZE_SM))
        self._position.pack(side="right", padx=(0, 10))
        titles = ctk.CTkFrame(row, fg_color=theme.TRANSPARENT)
        titles.pack(side="left", fill="x", expand=True)
        top = ctk.CTkFrame(titles, fg_color=theme.TRANSPARENT)
        top.pack(anchor="w")
        self._title = ctk.CTkLabel(top, text="", text_color=theme.TEXT, font=theme.font(theme.FONT_SIZE_MD, "bold", mono=True))
        self._title.pack(side="left")
        self._badge = ctk.CTkLabel(top, text="", height=22, corner_radius=11, font=theme.font(theme.FONT_SIZE_XS, "bold"))
        self._name = ctk.CTkLabel(titles, text="", anchor="w", text_color=theme.TEXT_MUTED, font=theme.font(theme.FONT_SIZE_SM))
        self._name.pack(anchor="w")

    def _build_preview(self, parent) -> None:
        self._preview = ImageView(parent, bg=theme.SURFACE_2, corner_radius=theme.RADIUS_INPUT)
        self._preview.pack(fill="both", expand=True, pady=(12, 0))
        self._crop = ctk.CTkLabel(
            self._preview, text="", height=26, corner_radius=13, fg_color=_OVERLAY, text_color=theme.TEXT_LABEL,
            font=theme.font(theme.FONT_SIZE_SM),
        )
        self._original_button = ctk.CTkButton(
            self._preview, text="Ver original", width=0, height=28, corner_radius=6, fg_color=_OVERLAY,
            hover_color=theme.SURFACE_2, border_width=1, border_color=theme.BORDER_INPUT, text_color=theme.TEXT,
            font=theme.font(theme.FONT_SIZE_SM), command=self._toggle_original,
        )

    def _build_date(self, parent) -> None:
        box = ctk.CTkFrame(parent, fg_color=theme.TRANSPARENT)
        box.pack(fill="x", pady=(12, 0))
        ctk.CTkLabel(
            box, text="Data escrita no canhoto (recorte)", text_color=theme.TEXT_MUTED, font=theme.font(theme.FONT_SIZE_SM),
        ).pack(anchor="w")
        self._date = ImageView(
            box, bg=theme.INPUT_BG, width=_DATE_BOX_WIDTH, height=_DATE_BOX_HEIGHT, corner_radius=theme.RADIUS_INPUT,
            border_width=2, border_color=theme.STATUS["warning"][0],
        )
        self._date.pack(anchor="w", pady=(6, 0))
        self._date.pack_propagate(False)

    # ------------------------------------------------------------------

    def clear(self) -> None:
        self._prepared = None
        self._header = None
        self._title.configure(text="")
        self._badge.pack_forget()
        self._name.configure(text="")
        self._position.configure(text="")
        self._hide_overlays()
        self._preview.set_text(_EMPTY)
        self._date.set_text("")

    def show_photo(self, title: str, status: Status, name: str, position: str) -> None:
        """The header of the open photo: kept up to date when its status changes.

        The list is redrawn every 250 ms while photos load, and a CTk configure redraws the whole widget: only
        what changed is touched, or the status pill flickers."""
        header = (title, status, name, position)
        if header == self._header:
            return
        self._header = header
        self._title.configure(text=title)
        text_color, bg_color = theme.STATUS[status_tone(status).value]
        self._badge.configure(text=status.label, text_color=text_color, fg_color=bg_color)
        if not self._badge.winfo_manager():
            self._badge.pack(side="left", padx=(10, 0))
        self._name.configure(text=name)
        self._position.configure(text=position)

    def show_loading(self) -> None:
        self._prepared = None
        self._hide_overlays()
        self._preview.set_text(_LOADING)
        self._date.set_text("")

    def show_images(self, prepared: Prepared) -> None:
        self._prepared = prepared
        self._original = False
        if prepared.error:
            self._hide_overlays()
            self._preview.set_text(prepared.error, theme.STATUS["error"][0])
            self._date.set_text("")
            return
        self._crop.configure(text=f"  {crop_label(prepared.strip is not None)}  ")
        self._crop.place(x=10, y=10)
        if prepared.strip is not None:  # without a strip the whole photo is already the original
            self._original_button.place(relx=1, x=-10, y=10, anchor="ne")
        else:
            self._original_button.place_forget()
        self._show_main()
        if prepared.date is None:
            self._date.set_text(_NO_DATE_BOX)
        else:
            self._date.set_image(prepared.date)

    def _hide_overlays(self) -> None:
        self._crop.place_forget()
        self._original_button.place_forget()

    def _toggle_original(self) -> None:
        self._original = not self._original
        self._show_main()

    def _show_main(self) -> None:
        prepared = self._prepared
        if prepared is None:
            return
        show_whole = self._original or prepared.strip is None
        self._preview.set_image(prepared.upright if show_whole else prepared.strip)
        self._original_button.configure(text="Ver recorte" if self._original else "Ver original")
