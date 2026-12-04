from typing import Callable

import customtkinter as ctk

from ui import theme
from ui.conference.view import ConferenceView


class UploadFrame(ctk.CTkFrame):
    """The upload screen: the review and the send of the work folder (Etapas 6 and 7)."""

    def __init__(self, parent, session, user_name: str, on_logout: Callable[[], None],
                 on_back: Callable[[], None] | None = None, relogin: Callable[[], None] | None = None):
        super().__init__(parent, fg_color=theme.BG, corner_radius=0)
        ConferenceView(
            self, user_name, on_logout=on_logout, on_back=on_back, session=session, relogin=relogin,
        ).pack(fill="both", expand=True)
