import tkinter.font
from tkinter import ttk
from typing import Literal

import customtkinter as ctk

from ui import theme
from ui.widgets.scrollbar import hide_when_idle
from utils.search_results import row_key
from utils.status import Tone, search_tone

STYLE = "Canhotos.Treeview"
_DASH = "—"
_HEADING_PAD_Y = 10

# (id, heading, width, anchor, stretch) of a Treeview column, shared by the tables of the app
Column = tuple[str, str, int, Literal["w", "center", "e"], bool]

_COLUMNS: list[Column] = [
    ("n",        "Nº",        56,  "center", False),
    ("nfe",      "NF-E",      104, "w",      False),
    ("cte",      "CT-E",      124, "w",      False),
    ("image",    "IMAGEM",    84,  "w",      False),
    ("driver",   "MOTORISTA", 140, "w",      True),  # stretches: gives the status room at the smallest window
    ("delivery", "ENTREGA",   92,  "w",      False),
    ("status",   "STATUS",    230, "w",      False),  # fits "CT-e não encontrado na planilha"
]


def scaled(widget, value: float) -> int:
    # ttk is not scaled by CustomTkinter: apply the Windows zoom by hand.
    return round(value * ctk.ScalingTracker.get_widget_scaling(widget))


def configure_style(widget) -> tuple[tkinter.font.Font, ...]:
    """Returns the fonts it created: the caller must keep them, or Python collects them, Tk deletes the
    named fonts and the Treeview falls back to the default font."""
    style = ttk.Style(widget)
    style.theme_use("clam")  # the only built-in theme that honors these colors on Windows
    body = tkinter.font.Font(family=theme.FONT_FAMILY, size=-scaled(widget, theme.FONT_SIZE_BODY))
    heading = tkinter.font.Font(
        family=theme.FONT_FAMILY, size=-scaled(widget, theme.FONT_SIZE_XS), weight="bold",
    )
    style.layout(STYLE, [(f"{STYLE}.treearea", {"sticky": "nswe"})])  # no border
    style.configure(
        STYLE, background=theme.SURFACE, fieldbackground=theme.SURFACE, foreground=theme.TEXT,
        rowheight=scaled(widget, 34), borderwidth=0, font=body,
    )
    style.map(STYLE, background=[("selected", theme.SURFACE_2)], foreground=[("selected", theme.TEXT)])
    # Horizontal padding kept small: the cells have none, so a larger one pushed the headings right of
    # the values below them.
    style.configure(
        f"{STYLE}.Heading", background=theme.SURFACE, foreground=theme.TEXT_MUTED, relief="flat",
        borderwidth=0, font=heading, padding=(scaled(widget, 2), scaled(widget, _HEADING_PAD_Y)),
    )
    style.map(f"{STYLE}.Heading", background=[("active", theme.SURFACE)])
    return body, heading


def _image_text(value) -> str:
    return value if value in ("Sim", "Não") else _DASH


def _delivery_text(delivery) -> str:
    return delivery.strftime("%d/%m") if delivery else _DASH


def _cte_text(cte: str, multiplicity: dict[str, int]) -> str:
    if cte in ("-", ""):
        return _DASH
    count = multiplicity.get(cte, 1)
    return f"{cte} · ×{count}" if count > 1 else cte


class ResultsTable(ctk.CTkFrame):
    """Search results in a ttk.Treeview: fast with hundreds of rows, and a row can be updated in
    place (its iid is the row_key: the NF-e, or the CT-e of a row without invoices). The whole row is
    drawn in the status color, except OK rows."""

    def __init__(self, parent):
        super().__init__(parent, fg_color=theme.SURFACE, corner_radius=0)
        self._fonts = configure_style(self)

        self._tree = ttk.Treeview(
            # The rows are read-only: a click shouldn't leave one highlighted
            self, columns=[c[0] for c in _COLUMNS], show="headings", style=STYLE, selectmode="none",
            takefocus=False,
        )
        for col, heading, width, anchor, stretch in _COLUMNS:
            self._tree.heading(col, text=heading, anchor=anchor)
            self._tree.column(col, width=scaled(self, width), minwidth=scaled(self, 40), anchor=anchor,
                              stretch=stretch)
        self._tree.tag_configure("odd", background=theme.SURFACE_2)
        for tone in Tone:
            if tone is not Tone.OK:
                self._tree.tag_configure(tone.value, foreground=theme.STATUS[tone.value][0])

        scrollbar = ctk.CTkScrollbar(
            self, command=self._tree.yview, width=theme.SCROLLBAR_WIDTH, fg_color=theme.TRANSPARENT,
            button_color=theme.SCROLLBAR_BUTTON, button_hover_color=theme.SCROLLBAR_BUTTON_HOVER,
        )
        self._tree.configure(yscrollcommand=hide_when_idle(scrollbar))
        heading_height = self._fonts[1].metrics("linespace") + 2 * scaled(self, _HEADING_PAD_Y)
        # The scrollbar starts below the headings: it scrolls the rows only and doesn't cut the line.
        # heading_height is in physical px, but a CTk widget's pack() scales pady by the zoom again.
        scaling = ctk.ScalingTracker.get_widget_scaling(self)
        scrollbar.pack(side="right", fill="y", padx=(0, 2), pady=((heading_height + 1) / scaling, 2))
        self._tree.pack(side="left", fill="both", expand=True)

        self._empty = ctk.CTkLabel(
            self, text="", text_color=theme.TEXT_MUTED, fg_color=theme.SURFACE, font=theme.font(theme.FONT_SIZE_INPUT),
        )

        # ttk can't draw a line under the headings with these colors: lay a 1 px line where they end.
        tkinter.Frame(self, height=1, bg=theme.BORDER, bd=0, highlightthickness=0).place(
            x=0, y=heading_height, relwidth=1,
        )

    # ------------------------------------------------------------------

    def _values(self, number: int, row: dict, multiplicity: dict[str, int]) -> tuple:
        return (
            number,
            row["NF-e"] if isinstance(row["NF-e"], int) else _DASH,  # a CT-e without invoices has none
            _cte_text(row["CT-e"], multiplicity), _image_text(row.get("Imagem")),
            row["Motorista"] or _DASH, _delivery_text(row["Entrega"]), row["Status"],
        )

    @staticmethod
    def _tags(index: int, row: dict) -> tuple[str, ...]:
        tags = ["odd"] if index % 2 else []
        tone = search_tone(row["Status"])
        if tone is not Tone.OK:
            tags.append(tone.value)
        return tuple(tags)

    def show(self, rows: list[dict], multiplicity: dict[str, int], empty_text: str = "") -> None:
        """Replace the table with `rows`. `empty_text` is shown when there is no row."""
        self._tree.delete(*self._tree.get_children())
        for index, row in enumerate(rows):
            self._insert(index, row, multiplicity)
        self._toggle_empty(empty_text)
        self._tree.yview_moveto(0)

    def append(self, row: dict, multiplicity: dict[str, int]) -> None:
        self._insert(len(self._tree.get_children()), row, multiplicity)
        self._toggle_empty("")

    def update_row(self, row: dict, multiplicity: dict[str, int]) -> bool:
        """Update a row on screen in place. False when the row is not shown (filtered out)."""
        iid = str(row_key(row))
        if not self._tree.exists(iid):
            return False
        index = self._tree.index(iid)
        self._tree.item(iid, values=self._values(index + 1, row, multiplicity), tags=self._tags(index, row))
        return True

    def refresh_multiplicity(self, multiplicity: dict[str, int], rows: list[dict]) -> None:
        """Rewrite only the CT-e column, after a new row changed how many share a CT-e."""
        by_iid = {str(row_key(row)): row for row in rows}
        for iid in self._tree.get_children():
            self._tree.set(iid, "cte", _cte_text(by_iid[iid]["CT-e"], multiplicity))

    def clear(self) -> None:
        self.show([], {}, "")

    def _insert(self, index: int, row: dict, multiplicity: dict[str, int]) -> None:
        self._tree.insert(
            "", "end", iid=str(row_key(row)), values=self._values(index + 1, row, multiplicity),
            tags=self._tags(index, row),
        )

    def _toggle_empty(self, empty_text: str) -> None:
        if empty_text and not self._tree.get_children():
            self._empty.configure(text=empty_text)
            self._empty.place(relx=0.5, rely=0.35, anchor="center")
        else:
            self._empty.place_forget()
