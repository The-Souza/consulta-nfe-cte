from collections.abc import Iterable

import customtkinter as ctk


def flow(frame: ctk.CTkFrame, widgets: Iterable, gap: int) -> None:
    """Places `widgets` inside `frame` left to right, starting a new line when the next one does not fit, and
    sets the frame's height to the lines used. Called again on every <Configure> of the frame."""
    width = frame.winfo_width()
    if width <= 1:
        return
    # winfo sizes are physical pixels; place() and height= take logical ones (CTk applies the zoom).
    scaling = ctk.ScalingTracker.get_widget_scaling(frame)
    gap_px = gap * scaling
    x = y = line_height = 0
    for widget in widgets:
        w, h = widget.winfo_reqwidth(), widget.winfo_reqheight()
        if x and x + w > width:
            x, y, line_height = 0, y + line_height + gap_px, 0
        widget.place(x=x / scaling, y=y / scaling)
        x += w + gap_px
        line_height = max(line_height, h)
    height = round((y + line_height) / scaling)
    if height != frame.cget("height"):  # the same height makes no new <Configure>, so no loop
        frame.configure(height=height)
