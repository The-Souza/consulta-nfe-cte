from datetime import date
from functools import partial
from typing import Callable

import customtkinter as ctk

from conference.dates import short
from conference.labels import selection_label
from ui import theme
from ui.icons import get_icon
from ui.widgets.flow import flow

_MAX_DATES = 9  # the 1–9 shortcuts of the panel use the same dates
_TEXT, _LINE, _OUTLINE = theme.BANNER["info"]
_BG = theme.STATUS["info"][1]
_NO_DATES = "nenhuma data na conferência ainda"
_PAD_X = 10


class BatchBar(ctk.CTkFrame):
    """"N selecionadas" over "Aplicar data: [14/11] [15/11]… · Marcar conferidas" (R8), shown with a selection.

    In two lines: the list beside the photo is too narrow for one, and the last button was squeezed out. The
    action sits at the bottom right; the dates wrap to more lines left of it when they do not fit (up to nine)."""

    def __init__(self, parent, on_apply: Callable[[date], None], on_confirm: Callable[[], None],
                 on_clear: Callable[[], None]):
        super().__init__(parent, fg_color=_BG, border_color=_LINE, border_width=1, corner_radius=theme.RADIUS_INPUT)
        self._on_apply = on_apply
        self._dates: list[date] | None = None
        self._flow_job: str | None = None
        top = ctk.CTkFrame(self, fg_color=theme.TRANSPARENT)
        top.pack(fill="x", padx=(_PAD_X, 6), pady=(6, 0))
        # Packed first: when the line is short of room, pack takes it from the last widget packed.
        ctk.CTkButton(
            top, text="", image=get_icon("x", 14, _TEXT), width=26, height=26, corner_radius=6,
            fg_color=theme.TRANSPARENT, hover_color=_OUTLINE, command=on_clear,
        ).pack(side="right")
        self._label = ctk.CTkLabel(top, text="", text_color=_TEXT, font=theme.font(theme.FONT_SIZE_SM, "bold"))
        self._label.pack(side="left")
        # The action at the bottom right, beside the dates, which wrap in the room left of it.
        bottom = ctk.CTkFrame(self, fg_color=theme.TRANSPARENT)
        bottom.pack(fill="x", padx=_PAD_X, pady=(theme.SPACE_XS, 8))
        self._button(bottom, "Marcar conferidas", on_confirm).pack(side="right", anchor="s", padx=(theme.SPACE_SM, 0))
        self._date_row = ctk.CTkFrame(bottom, fg_color=theme.TRANSPARENT, height=26)
        self._date_row.pack(side="left", fill="x", expand=True, anchor="n")
        self._date_row.bind("<Configure>", lambda _event: self._schedule_flow())
        self._title = ctk.CTkLabel(
            self._date_row, text="Aplicar data:", text_color=_TEXT, font=theme.font(theme.FONT_SIZE_SM),
        )
        self._items: list = [self._title]

    def _button(self, parent, text: str, command: Callable[[], None], mono: bool = False) -> ctk.CTkButton:
        return ctk.CTkButton(
            parent, text=text, width=0, height=26, corner_radius=6, border_width=1,
            fg_color=_BG, hover_color=_OUTLINE, border_color=_OUTLINE,
            text_color=_TEXT, font=theme.font(theme.FONT_SIZE_SM, mono=mono), command=command,
        )

    def update_selection(self, count: int, dates: list[date], hidden: int = 0) -> None:
        """`hidden`: how many checked photos the filter hides; the actions apply to them too (#51)."""
        self._label.configure(text=selection_label(count, hidden))
        dates = dates[:_MAX_DATES]
        if dates == self._dates:
            return  # rebuilding the buttons on every click would flicker
        self._dates = dates
        for item in self._items[1:]:
            item.destroy()
        if dates:
            items = [self._button(self._date_row, short(value), partial(self._on_apply, value), mono=True)
                     for value in dates]
        else:
            items = [ctk.CTkLabel(
                self._date_row, text=_NO_DATES, text_color=_TEXT, font=theme.font(theme.FONT_SIZE_SM),
            )]
        self._items = [self._title, *items]
        # A new item gets its size only once drawn: lay the line out again then, or they pile up.
        for item in items:
            item.bind("<Configure>", lambda _event: self._schedule_flow(), add="+")
        self._schedule_flow()

    def _schedule_flow(self) -> None:
        if self._flow_job is None:
            self._flow_job = self.after_idle(self._flow)

    def _flow(self) -> None:
        self._flow_job = None
        flow(self._date_row, self._items, theme.SPACE_XS)

    def destroy(self) -> None:
        if self._flow_job is not None:
            self.after_cancel(self._flow_job)
            self._flow_job = None
        super().destroy()
