from typing import Callable

import customtkinter as ctk

from conference.batch import Summary
from conference.labels import send_label, summary_parts
from ui import theme
from ui.widgets.buttons import link_button, set_enabled


class BottomBar(ctk.CTkFrame):
    """The old flow link on the left; the ready/pending summary and "Enviar N canhotos" on the right (R21)."""

    def __init__(self, parent, on_legacy: Callable[[], None], on_send: Callable[[], None]):
        super().__init__(parent, fg_color=theme.TRANSPARENT)
        link_button(self, "Usar o fluxo antigo", on_legacy).pack(side="left")

        self._send = ctk.CTkButton(
            self, text=send_label(0), compound="left", width=0, height=38, corner_radius=theme.RADIUS_INPUT,
            font=theme.font(theme.FONT_SIZE_INPUT, "bold"), command=on_send,
        )
        self._set_send(False)
        self._send.pack(side="right")
        self._rest = ctk.CTkLabel(self, text="", text_color=theme.TEXT_MUTED, font=theme.font(theme.FONT_SIZE_BODY))
        self._rest.pack(side="right", padx=(0, theme.SPACE_MD))
        self._ready = ctk.CTkLabel(
            self, text="", text_color=theme.STATUS["ok"][0], font=theme.font(theme.FONT_SIZE_BODY, "bold"),
        )
        self._ready.pack(side="right")

    def update_summary(self, summary: Summary, can_send: bool) -> None:
        """`can_send`: no read under way, or the photos ready now could change before the summary (R1)."""
        ready, rest = summary_parts(summary)
        # Green only when there is something ready; "Nenhuma pronta" stays muted.
        self._ready.configure(text=ready, text_color=theme.STATUS["ok"][0] if summary.ready else theme.TEXT_MUTED)
        self._rest.configure(text=rest)
        self._send.configure(text=send_label(summary.ready))
        self._set_send(bool(summary.ready) and can_send)

    def _set_send(self, enabled: bool) -> None:
        self._send.configure(
            fg_color=theme.PRIMARY if enabled else theme.SURFACE_2,
            hover_color=theme.PRIMARY_HOVER if enabled else theme.SURFACE_2,
        )
        set_enabled(self._send, enabled, "upload")
