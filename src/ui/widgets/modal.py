"""A dialog over the app window darkened as in the design, for the review and the send (Etapa 6 and 7)."""

import tkinter
from typing import Callable

import customtkinter as ctk

from ui import theme

MARGIN = 24  # between the dialog and the edges of the app window
_BACKDROP_ALPHA = 0.65
_RADIUS = 14
_SEE_THROUGH = theme.SEE_THROUGH
_GRAB_RETRY_MS = 50


class Modal:
    """Tk has no see-through frame: the darkened screen is a borderless window, half transparent, over the app
    window, and the dialog another one above it. Both follow the app window when it moves or is resized.

    The screen behind takes no input while it is open; Esc, Alt+F4 and `close()` call `on_close`. A subclass
    builds its content in `self.card`, then calls `show()`; `layout()` gives the dialog's size."""

    def __init__(self, parent, on_close: Callable[[], None]):
        self._top = parent.winfo_toplevel()
        self._on_close = on_close
        self._follow: str | None = None
        self._closed = False

        self._backdrop = tkinter.Toplevel(self._top, bg=theme.BACKDROP, bd=0, highlightthickness=0)
        self._backdrop.withdraw()
        self._backdrop.overrideredirect(True)
        self._backdrop.attributes("-alpha", _BACKDROP_ALPHA)
        self._backdrop.transient(self._top)

        # The corners Windows 11 rounds on request do not show on this borderless window: the window is see-through
        # and the card inside it draws its own round corners and border
        self.dialog = ctk.CTkToplevel(self._top, fg_color=_SEE_THROUGH)
        self.dialog.withdraw()
        self.dialog.overrideredirect(True)
        self.dialog.attributes("-transparentcolor", _SEE_THROUGH)
        self.card = ctk.CTkFrame(self.dialog, fg_color=theme.SURFACE, bg_color=_SEE_THROUGH, corner_radius=_RADIUS,
                                 border_width=1, border_color=theme.BORDER_INPUT)
        self.card.pack(fill="both", expand=True)
        # Owned by the backdrop, so Windows always keeps it above: a click on the dark area must not raise the
        # backdrop over the dialog
        self.dialog.transient(self._backdrop)
        self.dialog.bind("<Escape>", lambda _event: self.close())
        # Alt+F4 must not close one window alone and leave the dark backdrop locking the app
        for window in (self.dialog, self._backdrop):
            window.protocol("WM_DELETE_WINDOW", self.close)
        # A click on the dark area activates the backdrop and takes the focus there: it goes back to the dialog,
        # and an Esc that still lands on the backdrop closes it all the same
        self._backdrop.bind("<Escape>", lambda _event: self.close())
        for sequence in ("<Button>", "<FocusIn>"):
            self._backdrop.bind(sequence, lambda _event: self.dialog.focus_force())

    def show(self, focus: tkinter.Misc | None = None) -> None:
        """Once the content is built. `focus` gets the keyboard; the dialog itself when None."""
        self._place()
        self._backdrop.deiconify()
        self.dialog.deiconify()
        self.dialog.lift()
        # The app window's own changes only: its widgets' <Configure> reach this binding too
        self._follow = self._top.bind(
            "<Configure>", lambda event: self._place() if event.widget is self._top else None, add="+",
        )
        self._grab(focus or self.dialog)

    def layout(self, window_width: int, window_height: int) -> tuple[int, int]:
        """The dialog's width and height for the app window's size, all in logical pixels."""
        raise NotImplementedError

    def _place(self) -> None:
        """Over the app window: the backdrop covers it, the dialog is centered and never larger than it."""
        top = self._top
        x, y, width, height = top.winfo_rootx(), top.winfo_rooty(), top.winfo_width(), top.winfo_height()
        self._backdrop.geometry(f"{width}x{height}+{x}+{y}")
        # CTkToplevel.geometry scales the size by the Windows zoom, not the position
        scaling = ctk.ScalingTracker.get_window_scaling(top)
        dialog_width, dialog_height = self.layout(round(width / scaling), round(height / scaling))
        left = x + max((width - round(dialog_width * scaling)) // 2, 0)
        upper = y + max((height - round(dialog_height * scaling)) // 2, 0)
        self.dialog.geometry(f"{dialog_width}x{dialog_height}+{left}+{upper}")

    def _grab(self, focus: tkinter.Misc) -> None:
        """A borderless window takes the keys (Esc) only when given the focus, and the grab only once shown."""
        if self._closed:
            return  # closed right after opening: a retry on the gone window would fail forever
        try:
            self.dialog.grab_set()
        except tkinter.TclError:
            self.dialog.after(_GRAB_RETRY_MS, self._grab, focus)
            return
        # CTkToplevel gives the focus back to the widget that had it 10 ms after opening: taken after that
        self.dialog.after(_GRAB_RETRY_MS, lambda: None if self._closed else focus.focus_force())

    def close(self) -> None:
        self._on_close()

    def destroy(self) -> None:
        self._closed = True
        if self._follow is not None:
            self._top.unbind("<Configure>", self._follow)
        self.dialog.grab_release()
        self.dialog.destroy()
        self._backdrop.destroy()
