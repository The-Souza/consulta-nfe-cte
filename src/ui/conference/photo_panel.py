from datetime import date
from typing import Callable

import customtkinter as ctk

from conference.labels import status_tone
from conference.photo import Status
from ui import theme
from ui.conference.photo_fields import PhotoFields
from ui.icons import get_icon
from ui.widgets.buttons import set_enabled
from ui.widgets.image_view import ImageView
from utils.status import Tone
from ui.workers.images import Prepared

_DATE_BOX_WIDTH = 236
_DATE_BOX_HEIGHT = 104
_NARROW_DATE_BOX_WIDTH = 170
_DATE_CAPTION = "Data escrita no canhoto (recorte)"
_NARROW_DATE_CAPTION = "Data no canhoto (recorte)"
_FIELDS_GAP = 14  # between the date crop and the fields
_FIELDS_MIN_WIDTH = 300  # NF-e and date side by side without cutting the values nor their origins
_HINT = "↑ ↓ navegar  ·  1–9 data  ·  Enter confirmar e ir para a próxima"
_SHORT_HINT = "↑ ↓ navegar  ·  1–9 data  ·  Enter confirmar"
_EMPTY = "Selecione uma foto na lista."
_LOADING = "Preparando a foto…"
_SEARCHING = "Procurando a data…"
_NO_DATE_BOX = "Não foi possível localizar a data."


def _nav_button(parent, icon: str, command: Callable[[], None]) -> ctk.CTkButton:
    return ctk.CTkButton(
        parent, text="", image=get_icon(icon, 14, theme.TEXT), width=30, height=30, corner_radius=6,
        fg_color=theme.TRANSPARENT, hover_color=theme.SURFACE_2, border_width=1, border_color=theme.BORDER_INPUT,
        command=command,
    )


class PhotoPanel(ctk.CTkFrame):
    """The open photo (R9–R13): its invoice and status, the whole photo upright (what goes to the portal; the
    strip only serves to find the date box), the date box enlarged and, beside it, the fields."""

    def __init__(self, parent, on_previous: Callable[[], None], on_next: Callable[[], None],
                 on_nfe: Callable[[str], bool], on_date: Callable[[str], bool],
                 on_pick_date: Callable[[date], None], on_confirm: Callable[[], None],
                 on_discard: Callable[[], None], on_compare: Callable[[], None]):
        super().__init__(
            parent, fg_color=theme.SURFACE, border_color=theme.BORDER, border_width=1, corner_radius=theme.RADIUS_CARD,
        )
        self._header: tuple | None = None  # what the header shows now
        inner = ctk.CTkFrame(self, fg_color=theme.TRANSPARENT)
        inner.pack(fill="both", expand=True, padx=theme.SPACE_LG, pady=14)
        self._build_header(inner, on_previous, on_next)
        # What the portal said about the invoice (R14), packed only when there is something to say
        self._notice = ctk.CTkLabel(inner, text="", anchor="w", font=theme.font(theme.FONT_SIZE_SM))
        self._shown_notice: tuple | None = None
        self._build_duplicate(inner, on_compare)
        # Packed from the bottom up, before the photo: on a short window the photo shrinks, never the fields
        # nor the buttons
        self._build_actions(inner, on_confirm, on_discard)
        row = ctk.CTkFrame(inner, fg_color=theme.TRANSPARENT)
        row.pack(side="bottom", fill="x", pady=(12, 0))
        self._build_date(row)
        self.fields = PhotoFields(row, on_nfe=on_nfe, on_date=on_date, on_pick_date=on_pick_date)
        self.fields.pack(side="left", fill="x", expand=True, anchor="n", padx=(_FIELDS_GAP, 0))
        self._narrow = False
        row.bind("<Configure>", lambda event: self._fit_date_box(event.width), add="+")
        self._preview = ImageView(inner, bg=theme.SURFACE_2, corner_radius=theme.RADIUS_INPUT, height=60)
        self._preview.pack(fill="both", expand=True, pady=(12, 0))
        self.clear()

    def _build_actions(self, parent, on_confirm: Callable[[], None], on_discard: Callable[[], None]) -> None:
        """"Descartar foto" and "Confirmar e próxima" at the bottom right, as in the design (R17, R18)."""
        row = ctk.CTkFrame(parent, fg_color=theme.TRANSPARENT)
        row.pack(side="bottom", fill="x", pady=(10, 0))
        self._confirm = ctk.CTkButton(
            row, text="Confirmar e próxima", image=get_icon("check", 16, theme.TEXT_ON_PRIMARY), compound="left",
            width=0, height=38, corner_radius=theme.RADIUS_INPUT, fg_color=theme.PRIMARY,
            hover_color=theme.PRIMARY_HOVER, text_color=theme.TEXT_ON_PRIMARY,
            font=theme.font(theme.FONT_SIZE_INPUT, "bold"), command=on_confirm,
        )
        self._confirm.pack(side="right")
        self._discard = ctk.CTkButton(
            row, text="Descartar foto", width=0, height=38, corner_radius=theme.RADIUS_INPUT,
            fg_color=theme.TRANSPARENT, hover_color=theme.SURFACE_2, border_width=1,
            border_color=theme.BORDER_INPUT, text_color=theme.TEXT, font=theme.font(theme.FONT_SIZE_INPUT),
            command=on_discard,
        )
        self._discard.pack(side="right", padx=(0, 10))
        # The keyboard of the review (R16) at the left of the buttons, as in the design. A narrower panel gets
        # the short text, and wraps it as a last resort, instead of cutting it
        font = theme.font(theme.FONT_SIZE_SM)
        hint = ctk.CTkLabel(row, text=_HINT, anchor="w", justify="left", text_color=theme.TEXT_MUTED, font=font)
        hint.pack(side="left", fill="x", expand=True, padx=(0, 10))

        def fit(_event=None) -> None:
            # winfo sizes are physical pixels; the font measures and CTk's wraplength are logical
            scaling = ctk.ScalingTracker.get_widget_scaling(row)
            buttons = self._confirm.winfo_reqwidth() + self._discard.winfo_reqwidth()
            free = max(int((row.winfo_width() - buttons) / scaling) - 30, 120)
            text = _HINT if font.measure(_HINT) <= free else _SHORT_HINT
            if hint.cget("text") != text or hint.cget("wraplength") != free:
                hint.configure(text=text, wraplength=free)

        row.bind("<Configure>", fit)

    def _set_actions(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        # A CTk configure redraws the button: only on a change
        if self._confirm.cget("state") != state:
            set_enabled(self._confirm, enabled, "check")  # the icon is dimmed too, not only the text
        if self._discard.cget("state") != state:
            self._discard.configure(state=state)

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

    def _build_duplicate(self, parent, on_compare: Callable[[], None]) -> None:
        """The red notice of a duplicate (R19), in the place of the portal's notice: packed only when shown."""
        strong, bg_color = theme.STATUS["error"]
        soft, line, _ = theme.BANNER["error"]
        self._duplicate = ctk.CTkFrame(
            parent, fg_color=bg_color, border_color=line, border_width=1, corner_radius=theme.RADIUS_INPUT,
        )
        button = ctk.CTkButton(
            self._duplicate, text="Comparar as duas", width=0, height=28, corner_radius=6, fg_color=strong,
            hover_color=strong, text_color=theme.BG, font=theme.font(theme.FONT_SIZE_SM, "bold"),
            command=on_compare,
        )
        button.pack(side="right", padx=(10, theme.SPACE_MD), pady=theme.SPACE_SM)
        self._duplicate_text = ctk.CTkLabel(
            self._duplicate, text="", anchor="w", justify="left", text_color=soft, font=theme.font(theme.FONT_SIZE_BODY),
        )
        self._duplicate_text.pack(side="left", fill="x", expand=True, padx=(theme.SPACE_MD, 0), pady=theme.SPACE_SM)

        def wrap(_event=None) -> None:
            # winfo sizes are physical pixels; CTk scales wraplength by the Windows zoom
            scaling = ctk.ScalingTracker.get_widget_scaling(self._duplicate)
            free = (self._duplicate.winfo_width() - button.winfo_reqwidth()) / scaling - 2 * theme.SPACE_MD - 10
            wraplength = max(int(free), 120)
            if self._duplicate_text.cget("wraplength") != wraplength:
                self._duplicate_text.configure(wraplength=wraplength)

        self._duplicate.bind("<Configure>", wrap)

    def _fit_date_box(self, width: int) -> None:
        """A narrower date crop when the panel is narrow: at full width the fields beside it would cut the NF-e,
        the date and their origins. Same height, so the photo above keeps its room. `width` in physical px."""
        # winfo sizes are physical pixels; the widths below are logical
        free = width / ctk.ScalingTracker.get_widget_scaling(self) - _DATE_BOX_WIDTH - _FIELDS_GAP
        narrow = free < _FIELDS_MIN_WIDTH
        if narrow != self._narrow:
            self._narrow = narrow
            self._date.configure(width=_NARROW_DATE_BOX_WIDTH if narrow else _DATE_BOX_WIDTH)
            # The caption is wider than the narrow crop and would hold the column at its width
            self._date_caption.configure(text=_NARROW_DATE_CAPTION if narrow else _DATE_CAPTION)

    def _build_date(self, parent) -> None:
        box = ctk.CTkFrame(parent, fg_color=theme.TRANSPARENT)
        box.pack(side="left", anchor="n")
        self._date_caption = ctk.CTkLabel(
            box, text=_DATE_CAPTION, text_color=theme.TEXT_MUTED, font=theme.font(theme.FONT_SIZE_SM),
        )
        self._date_caption.pack(anchor="w")
        self._date = ImageView(
            box, bg=theme.INPUT_BG, width=_DATE_BOX_WIDTH, height=_DATE_BOX_HEIGHT, corner_radius=theme.RADIUS_INPUT,
            border_width=1, border_color=theme.BORDER,
        )
        self._date.pack(anchor="w", pady=(6, 0))
        self._date.pack_propagate(False)

    # ------------------------------------------------------------------

    def clear(self) -> None:
        self._header = None
        self._title.configure(text="")
        self._badge.pack_forget()
        self._name.configure(text="")
        self._position.configure(text="")
        self._preview.set_text(_EMPTY)
        self._date.set_text("")
        self.fields.clear()
        self.show_notice(None)
        self.show_duplicate(None)
        self._set_actions(False)

    def show_photo(self, title: str, status: Status, name: str, position: str) -> None:
        """The header of the open photo: kept up to date when its status changes.

        The list is redrawn every 250 ms while photos load, and a CTk configure redraws the whole widget: only
        what changed is touched, or the status pill flickers."""
        self._set_actions(True)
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

    def show_notice(self, notice: tuple[str, Tone] | None) -> None:
        """The portal's answer under the title (R14). Redrawn only when it changes: the list redraws often."""
        if notice == self._shown_notice:
            return
        self._shown_notice = notice
        if notice is None:
            self._notice.pack_forget()
            return
        text, tone = notice
        color = theme.TEXT_MUTED if tone is Tone.NEUTRAL else theme.STATUS[tone.value][0]
        self._notice.configure(text=text, text_color=color)
        if not self._notice.winfo_manager():
            self._notice.pack(fill="x", pady=(8, 0), before=self._preview)

    def show_duplicate(self, text: str | None) -> None:
        """Redrawn only when it changes, as the portal's notice."""
        if text is None:
            self._duplicate.pack_forget()
            return
        if self._duplicate_text.cget("text") != text:
            self._duplicate_text.configure(text=text)
        if not self._duplicate.winfo_manager():
            self._duplicate.pack(fill="x", pady=(8, 0), before=self._preview)

    def show_loading(self) -> None:
        self._preview.set_text(_LOADING)
        self._date.set_text(_SEARCHING)

    def show_images(self, prepared: Prepared) -> None:
        if prepared.error:
            self._preview.set_text(prepared.error, theme.STATUS["error"][0])
            self._date.set_text("")
            return
        self._preview.set_image(prepared.upright)
        if prepared.date is None:
            self._date.set_text(_NO_DATE_BOX)
        else:
            self._date.set_image(prepared.date)
