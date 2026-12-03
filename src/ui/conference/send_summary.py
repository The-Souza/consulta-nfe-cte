"""The summary before sending (R1 of Etapa 7): one line per delivery date, what stays in the review, and
"Voltar" / "Enviar" at the bottom."""

from typing import Callable

import customtkinter as ctk

from conference.send import Group
from conference.send_labels import already_sent_note, group_line, pending_note, summary_title
from ui import theme
from ui.widgets.modal import MARGIN, Modal
from ui.widgets.scrollbar import use_theme_width

_WIDTH = 440
_PADDING = theme.SPACE_XL
_LINE_HEIGHT = 34
_MAX_LINES = 6  # more dates than this scroll


class SendSummary(Modal):
    """"Enviar" calls `on_send`; "Voltar", Esc and Alt+F4 call `on_close`. Enter does nothing: a send cannot be
    undone, so it takes a click."""

    def __init__(self, parent, groups: list[Group], pending: int, already_sent: int,
                 on_send: Callable[[], None], on_close: Callable[[], None]):
        super().__init__(parent, on_close)
        self._main = ctk.CTkFrame(self.card, fg_color=theme.TRANSPARENT)
        self._main.pack(fill="both", expand=True, padx=_PADDING, pady=_PADDING)
        self._build_buttons(on_send)
        count = sum(len(group.names) for group in groups)
        ctk.CTkLabel(self._main, text=summary_title(count), anchor="w", height=24, text_color=theme.TEXT,
                     font=theme.font(17, "bold")).pack(fill="x")
        ctk.CTkLabel(self._main, text="Um envio por data de entrega:", anchor="w", text_color=theme.TEXT_MUTED,
                     font=theme.font(theme.FONT_SIZE_BODY)).pack(fill="x", pady=(theme.SPACE_XS, theme.SPACE_SM))
        self._build_lines(groups)
        for note in (pending_note(pending), already_sent_note(already_sent)):
            if note:
                ctk.CTkLabel(self._main, text=note, anchor="w", height=18, text_color=theme.TEXT_MUTED,
                             font=theme.font(theme.FONT_SIZE_SM)).pack(fill="x", pady=(theme.SPACE_SM, 0))
        self.dialog.update_idletasks()
        scaling = ctk.ScalingTracker.get_widget_scaling(self._main)
        self._natural_height = round(self._main.winfo_reqheight() / scaling) + 2 * _PADDING
        self.show()

    def _build_buttons(self, on_send: Callable[[], None]) -> None:
        # Packed first, at the bottom: a short window cuts the lines, never the buttons
        row = ctk.CTkFrame(self._main, fg_color=theme.TRANSPARENT)
        row.pack(side="bottom", fill="x", pady=(theme.SPACE_LG, 0))
        ctk.CTkButton(
            row, text="Enviar", width=110, height=36, corner_radius=theme.RADIUS_INPUT, fg_color=theme.PRIMARY,
            hover_color=theme.PRIMARY_HOVER, text_color=theme.TEXT_ON_PRIMARY,
            font=theme.font(theme.FONT_SIZE_INPUT, "bold"), command=on_send,
        ).pack(side="right")
        ctk.CTkButton(
            row, text="Voltar", width=110, height=36, corner_radius=theme.RADIUS_INPUT, fg_color=theme.TRANSPARENT,
            hover_color=theme.SURFACE_2, border_width=1, border_color=theme.BORDER_INPUT, text_color=theme.TEXT,
            font=theme.font(theme.FONT_SIZE_INPUT), command=self.close,
        ).pack(side="right", padx=(0, theme.SPACE_SM))

    def _build_lines(self, groups: list[Group]) -> None:
        if len(groups) > _MAX_LINES:
            box = ctk.CTkScrollableFrame(
                self._main, height=_MAX_LINES * _LINE_HEIGHT, fg_color=theme.BG, corner_radius=theme.RADIUS_INPUT,
                scrollbar_button_color=theme.SCROLLBAR_BUTTON, scrollbar_button_hover_color=theme.SCROLLBAR_BUTTON_HOVER,
            )
            use_theme_width(box)
        else:
            box = ctk.CTkFrame(self._main, fg_color=theme.BG, corner_radius=theme.RADIUS_INPUT)
        box.pack(fill="both", expand=True)
        for index, group in enumerate(groups):
            day, count = group_line(group)
            line = ctk.CTkFrame(box, fg_color=theme.TRANSPARENT, height=_LINE_HEIGHT)
            line.pack(fill="x", padx=theme.SPACE_MD, pady=(theme.SPACE_XS if index == 0 else 0,
                                                            theme.SPACE_XS if index == len(groups) - 1 else 0))
            line.pack_propagate(False)
            ctk.CTkLabel(line, text=day, text_color=theme.TEXT,
                         font=theme.font(theme.FONT_SIZE_BODY, mono=True)).pack(side="left")
            ctk.CTkLabel(line, text=count, text_color=theme.TEXT_MUTED,
                         font=theme.font(theme.FONT_SIZE_BODY)).pack(side="right")

    def layout(self, window_width: int, window_height: int) -> tuple[int, int]:
        return min(_WIDTH, window_width - 2 * MARGIN), min(self._natural_height, window_height - 2 * MARGIN)
