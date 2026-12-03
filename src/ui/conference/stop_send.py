"""Asked when the screen or the app is left during a send (D5 of Etapa 7)."""

from typing import Callable

import customtkinter as ctk

from ui import theme
from ui.widgets.modal import MARGIN, Modal

_WIDTH = 420
_PADDING = theme.SPACE_XL
_TITLE = "Parar o envio e sair?"
_TEXT = "A NF-e em andamento termina; as que não foram enviadas continuam na pasta."
_TEXT_PAUSED = "O envio está pausado; as que não foram enviadas continuam na pasta."
_STOPPING = "Parando…"


class StopSend(Modal):
    """"Parar e sair" calls `on_stop`; the other button, Esc and Alt+F4 call `on_close`, except while it stops.
    Paused, nothing is under way and closing does not resume it: the text and the button say so."""

    def __init__(self, parent, paused: bool, on_stop: Callable[[], None], on_close: Callable[[], None]):
        super().__init__(parent, on_close)
        self._stopping = False
        main = ctk.CTkFrame(self.card, fg_color=theme.TRANSPARENT)
        main.pack(fill="both", expand=True, padx=_PADDING, pady=_PADDING)
        row = ctk.CTkFrame(main, fg_color=theme.TRANSPARENT)
        row.pack(side="bottom", fill="x", pady=(theme.SPACE_LG, 0))
        self._keep = ctk.CTkButton(
            row, text="Voltar ao envio" if paused else "Continuar enviando", width=172, height=36, corner_radius=theme.RADIUS_INPUT, fg_color=theme.PRIMARY,
            hover_color=theme.PRIMARY_HOVER, text_color=theme.TEXT_ON_PRIMARY,
            font=theme.font(theme.FONT_SIZE_INPUT, "bold"), command=self.close,
        )
        self._keep.pack(side="right")
        self._stop = ctk.CTkButton(
            row, text="Parar e sair", width=120, height=36, corner_radius=theme.RADIUS_INPUT,
            fg_color=theme.TRANSPARENT, hover_color=theme.SURFACE_2, border_width=1, border_color=theme.BORDER_INPUT,
            text_color=theme.TEXT, font=theme.font(theme.FONT_SIZE_INPUT), command=on_stop,
        )
        self._stop.pack(side="right", padx=(0, theme.SPACE_SM))
        ctk.CTkLabel(main, text=_TITLE, anchor="w", height=24, text_color=theme.TEXT,
                     font=theme.font(17, "bold")).pack(fill="x")
        ctk.CTkLabel(main, text=_TEXT_PAUSED if paused else _TEXT, anchor="w", justify="left", wraplength=_WIDTH - 2 * _PADDING,
                     text_color=theme.TEXT_MUTED, font=theme.font(theme.FONT_SIZE_BODY),
                     ).pack(fill="x", pady=(theme.SPACE_XS, 0))
        self.dialog.update_idletasks()
        scaling = ctk.ScalingTracker.get_widget_scaling(main)
        self._natural_height = round(main.winfo_reqheight() / scaling) + 2 * _PADDING
        self.show(focus=self._keep)

    def stopping(self) -> None:
        """Until the invoice under way ends: nothing to click, and Esc no longer takes it back."""
        self._stopping = True
        self._stop.configure(text=_STOPPING, state="disabled")
        self._keep.configure(state="disabled")

    def close(self) -> None:
        if not self._stopping:
            super().close()

    def layout(self, window_width: int, window_height: int) -> tuple[int, int]:
        return min(_WIDTH, window_width - 2 * MARGIN), min(self._natural_height, window_height - 2 * MARGIN)
