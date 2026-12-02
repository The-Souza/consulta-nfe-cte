"""The "Comparar as duas" dialog (R19, R23): two photos with the same invoice number, one row each, over the
screen darkened as in the design."""

import tkinter
from typing import Callable

import customtkinter as ctk

from conference.compare import sharpness_label, sharper
from conference.dates import full
from conference.labels import hint_label, status_tone
from conference.names import shorten_middle
from conference.photo import Photo, Status
from ui import theme
from ui.icons import get_icon
from ui.titlebar import round_corners
from ui.widgets.image_view import ImageView
from ui.workers.images import Prepared
from utils.status import Tone

_WIDTH = 860
_MAX_HEIGHT = 780
# Below this the dialog is compact: smaller margin, wider side column and the two choices side by side, so the
# photos shrink and the buttons never leave the window (1366×768 laptop at 125%: about 550 px)
_COMPACT_BELOW = 560
_MARGIN = 24  # between the dialog and the edges of the app window
_COMPACT_MARGIN = 12
_BACKDROP_ALPHA = 0.65
_SIDE_WIDTH = 260
_COMPACT_SIDE_WIDTH = 360
_CLOSE_ROOM = 60  # the X beside the intro
_FOOTER_ROOM = 170  # "Decidir depois" beside the footer text
_CARD_BG = theme.BG
_LOADING = "Preparando a foto…"
_INTRO = (
    "Fique com a mais legível. A outra é descartada e não é enviada. "
    "Se uma delas já tinha data conferida, a data passa para a que ficar."
)
_FOOTER = (
    "São notas diferentes? Clique em “O número desta está errado” na foto com a leitura errada. "
    "O número dela é apagado e o cursor vai para o campo NF-e."
)
_GRAB_RETRY_MS = 50


class CompareDialog:
    """`photos` are the open photo and its duplicate, with their status. The screen behind takes no input
    while it is open; "Decidir depois", the X and Esc call `on_close`, and the choices `on_keep` and `on_wrong`.

    Tk has no see-through frame: the darkened screen is a borderless window, half transparent, over the app
    window, and the dialog another one above it. Both follow the app window when it moves or is resized."""

    def __init__(self, parent, nfe: int, photos: list[tuple[str, Photo, Status]],
                 on_keep: Callable[[str, str], None], on_wrong: Callable[[str], None],
                 on_close: Callable[[], None]):
        self._top = parent.winfo_toplevel()
        self._on_close = on_close
        self._views: dict[str, ImageView] = {}
        self._sides: list[tuple[ctk.CTkFrame, ctk.CTkButton, ctk.CTkButton]] = []
        self._hints: list[ctk.CTkLabel] = []
        self._compact: bool | None = None
        self._wrap_width: int | None = None

        self._backdrop = tkinter.Toplevel(self._top, bg=theme.BACKDROP, bd=0, highlightthickness=0)
        self._backdrop.withdraw()
        self._backdrop.overrideredirect(True)
        self._backdrop.attributes("-alpha", _BACKDROP_ALPHA)
        self._backdrop.transient(self._top)

        self._dialog = ctk.CTkToplevel(self._top, fg_color=theme.SURFACE)
        self._dialog.withdraw()
        self._dialog.overrideredirect(True)
        # Owned by the backdrop, so Windows always keeps it above: a click on the dark area must not raise the
        # backdrop over the dialog
        self._dialog.transient(self._backdrop)
        self._dialog.bind("<Escape>", lambda _event: self.close())
        # Alt+F4 must not close one window alone and leave the dark backdrop locking the app: it is "Decidir depois"
        for window in (self._dialog, self._backdrop):
            window.protocol("WM_DELETE_WINDOW", self.close)
        # A click on the dark area activates the backdrop and takes the focus there: it goes back to the dialog,
        # and an Esc that still lands on the backdrop closes it all the same
        self._backdrop.bind("<Escape>", lambda _event: self.close())
        for sequence in ("<Button>", "<FocusIn>"):
            self._backdrop.bind(sequence, lambda _event: self._dialog.focus_force())
        self._build(nfe, photos, on_keep, on_wrong)

        self._place()
        self._backdrop.deiconify()
        self._dialog.deiconify()
        round_corners(self._dialog, theme.BORDER_INPUT)
        self._dialog.lift()
        # The app window's own changes only: its widgets' <Configure> reach this binding too
        self._follow = self._top.bind(
            "<Configure>", lambda event: self._place() if event.widget is self._top else None, add="+",
        )
        self._grab()

    def _place(self) -> None:
        """Over the app window: the backdrop covers it, the dialog is centered and never larger than it."""
        top = self._top
        x, y, width, height = top.winfo_rootx(), top.winfo_rooty(), top.winfo_width(), top.winfo_height()
        self._backdrop.geometry(f"{width}x{height}+{x}+{y}")
        # CTkToplevel.geometry scales the size by the Windows zoom, not the position
        scaling = ctk.ScalingTracker.get_window_scaling(top)
        window_width, window_height = round(width / scaling), round(height / scaling)
        # One decision for the margin and the layout, or they would switch at two different heights
        compact = window_height - 2 * _MARGIN < _COMPACT_BELOW
        margin = _COMPACT_MARGIN if compact else _MARGIN
        dialog_height = min(_MAX_HEIGHT, window_height - 2 * margin)
        dialog_width = min(_WIDTH, window_width - 2 * margin)
        self._set_compact(compact)
        self._set_wrap(dialog_width)
        left = x + max((width - round(dialog_width * scaling)) // 2, 0)
        upper = y + max((height - round(dialog_height * scaling)) // 2, 0)
        self._dialog.geometry(f"{dialog_width}x{dialog_height}+{left}+{upper}")

    def _set_compact(self, compact: bool) -> None:
        """The two choices one above the other at the foot of the side column, or side by side in a wider one."""
        if compact == self._compact:
            return
        self._compact = compact
        side_width = _COMPACT_SIDE_WIDTH if compact else _SIDE_WIDTH
        for label in self._hints:
            label.configure(wraplength=side_width)
        for side, keep, wrong in self._sides:
            side.configure(width=side_width)
            keep.pack_forget()
            wrong.pack_forget()
            if compact:
                keep.pack(side="left", ipadx=6)
                wrong.pack(side="left", padx=(theme.SPACE_SM, 0), ipadx=2)
            else:
                wrong.pack(side="bottom", anchor="w", ipadx=2)
                keep.pack(side="bottom", anchor="w", pady=(0, 6), ipadx=6)

    def _set_wrap(self, dialog_width: int) -> None:
        """The intro and the footer wrap at the dialog's real width, not a fixed one."""
        if dialog_width == self._wrap_width:
            return
        self._wrap_width = dialog_width
        inner = dialog_width - 2 * theme.SPACE_XL
        self._intro.configure(wraplength=inner - _CLOSE_ROOM)
        self._footer.configure(wraplength=inner - _FOOTER_ROOM)

    def _grab(self) -> None:
        """A borderless window takes the keys (Esc) only when given the focus, and the grab only once shown."""
        try:
            self._dialog.grab_set()
        except tkinter.TclError:
            self._dialog.after(_GRAB_RETRY_MS, self._grab)
            return
        # CTkToplevel gives the focus back to the widget that had it 10 ms after opening: taken after that
        self._dialog.after(_GRAB_RETRY_MS, self._dialog.focus_force)

    # ------------------------------------------------------------------

    def _build(self, nfe: int, photos, on_keep, on_wrong) -> None:
        (_, first, _), (_, second, _) = photos
        best = sharper(first, second)
        main = ctk.CTkFrame(self._dialog, fg_color=theme.TRANSPARENT)
        main.pack(fill="both", expand=True, padx=theme.SPACE_XL, pady=theme.SPACE_XL)
        self._build_header(main, nfe)
        self._build_footer(main)
        # Both rows always the same height: packed, the second one would be squeezed on a short window
        rows = ctk.CTkFrame(main, fg_color=theme.TRANSPARENT)
        rows.pack(fill="both", expand=True)
        rows.grid_columnconfigure(0, weight=1)
        names = [photo.name for _, photo, _ in photos]
        for index, ((role, photo, status), other) in enumerate(zip(photos, (second, first))):
            rows.grid_rowconfigure(index, weight=1, uniform="row")
            is_best = photo.name == best
            card = ctk.CTkFrame(
                rows, fg_color=_CARD_BG, corner_radius=10, border_width=1,
                border_color=theme.SELECTED_BORDER if is_best else theme.BORDER,
            )
            card.grid(row=index, column=0, sticky="nsew", pady=(14, 0))
            self._build_card(card, role, photo, status, other, is_best,
                             on_keep=lambda kept=photo.name: on_keep(kept, next(n for n in names if n != kept)),
                             on_wrong=lambda name=photo.name: on_wrong(name))

    def _build_header(self, parent, nfe: int) -> None:
        row = ctk.CTkFrame(parent, fg_color=theme.TRANSPARENT)
        row.pack(fill="x")
        ctk.CTkButton(
            row, text="", image=get_icon("x", 14, theme.TEXT), width=32, height=32, corner_radius=theme.RADIUS_INPUT,
            fg_color=theme.TRANSPARENT, hover_color=theme.SURFACE_2, border_width=1, border_color=theme.BORDER_INPUT,
            command=self.close,
        ).pack(side="right", anchor="n", padx=(theme.SPACE_MD, 0))
        texts = ctk.CTkFrame(row, fg_color=theme.TRANSPARENT)
        texts.pack(side="left", fill="x", expand=True)
        title = ctk.CTkFrame(texts, fg_color=theme.TRANSPARENT)
        title.pack(anchor="w")
        ctk.CTkLabel(title, text="Duas fotos da NF-e ", height=22, text_color=theme.TEXT,
                     font=theme.font(17, "bold")).pack(side="left")
        ctk.CTkLabel(title, text=str(nfe), height=22, text_color=theme.TEXT,
                     font=theme.font(17, "bold", mono=True)).pack(side="left")
        self._intro = ctk.CTkLabel(
            texts, text=_INTRO, anchor="w", justify="left", text_color=theme.TEXT_MUTED,
            font=theme.font(theme.FONT_SIZE_BODY),
        )
        self._intro.pack(anchor="w", pady=(theme.SPACE_XS, 0))

    def _build_footer(self, parent) -> None:
        row = ctk.CTkFrame(parent, fg_color=theme.TRANSPARENT)
        row.pack(side="bottom", fill="x", pady=(14, 0))
        ctk.CTkButton(
            row, text="Decidir depois", width=0, height=36, corner_radius=theme.RADIUS_INPUT,
            fg_color=theme.TRANSPARENT, hover_color=theme.SURFACE_2, border_width=1, border_color=theme.BORDER_INPUT,
            text_color=theme.TEXT, font=theme.font(theme.FONT_SIZE_INPUT), command=self.close,
        ).pack(side="right")
        self._footer = ctk.CTkLabel(
            row, text=_FOOTER, anchor="w", justify="left", text_color=theme.TEXT_MUTED,
            font=theme.font(theme.FONT_SIZE_SM),
        )
        self._footer.pack(side="left")

    def _build_card(self, card, role: str, photo: Photo, status: Status, other: Photo, best: bool,
                    on_keep: Callable[[], None], on_wrong: Callable[[], None]) -> None:
        inner = ctk.CTkFrame(card, fg_color=theme.TRANSPARENT)
        inner.pack(fill="both", expand=True, padx=14, pady=14)

        head = ctk.CTkFrame(inner, fg_color=theme.TRANSPARENT)
        head.pack(fill="x")
        ctk.CTkLabel(head, text=role, height=20, text_color=theme.TEXT,
                     font=theme.font(theme.FONT_SIZE_BODY, "bold")).pack(side="left")
        if best:
            ok_text, ok_bg = theme.STATUS["ok"]
            ctk.CTkLabel(
                head, text=" Mais nítida", image=get_icon("check", 11, ok_text), compound="left", height=20,
                corner_radius=10, fg_color=ok_bg, text_color=ok_text, font=theme.font(theme.FONT_SIZE_XS),
            ).pack(side="left", padx=(theme.SPACE_SM, 0), ipadx=4)
        text_color, bg_color = theme.STATUS[status_tone(status).value]
        ctk.CTkLabel(
            head, text=status.label, height=20, corner_radius=10, fg_color=bg_color, text_color=text_color,
            font=theme.font(theme.FONT_SIZE_XS, "bold"),
        ).pack(side="right", ipadx=4)
        ctk.CTkLabel(head, text=shorten_middle(photo.name, 56), height=20, text_color=theme.TEXT_MUTED,
                     font=theme.font(theme.FONT_SIZE_SM)).pack(side="left", padx=(theme.SPACE_SM, 0))

        body = ctk.CTkFrame(inner, fg_color=theme.TRANSPARENT)
        body.pack(fill="both", expand=True, pady=(10, 0))
        side = ctk.CTkFrame(body, fg_color=theme.TRANSPARENT, width=_SIDE_WIDTH, height=1)
        side.pack(side="right", fill="y", padx=(theme.SPACE_LG, 0))
        side.pack_propagate(False)
        # Only the whole photo, to tell whether both are the same receipt: the date is reviewed in the panel
        preview = ImageView(body, bg=theme.SURFACE_2, corner_radius=theme.RADIUS_INPUT, height=60)
        preview.pack(side="left", fill="both", expand=True)
        preview.set_text(_LOADING)
        self._views[photo.name] = preview
        self._build_side(side, photo, other, best, on_keep, on_wrong)

    def _build_side(self, side, photo: Photo, other: Photo, best: bool,
                    on_keep: Callable[[], None], on_wrong: Callable[[], None]) -> None:
        """Data, when it was received and the sharpness, 6 px apart, as in the design, and the two choices at the
        bottom, level with the foot of the photo (placed by `_set_compact`). Packed first, so a short card cuts
        the texts, never the buttons."""
        buttons = ctk.CTkFrame(side, fg_color=theme.TRANSPARENT)
        buttons.pack(side="bottom", fill="x")
        soft = theme.STATUS["connection"][0]
        wrong = ctk.CTkButton(
            buttons, text="O número desta está errado", image=get_icon("pen-line", 13, soft), compound="left",
            width=0, height=30, corner_radius=theme.RADIUS_INPUT, fg_color=theme.TRANSPARENT,
            hover_color=theme.SURFACE_2, border_width=1, border_color=theme.BANNER["connection"][1],
            text_color=soft, font=theme.font(theme.FONT_SIZE_SM), command=on_wrong,
        )
        keep = ctk.CTkButton(
            buttons, text="Ficar com esta", width=0, height=34, corner_radius=theme.RADIUS_INPUT,
            fg_color=theme.PRIMARY if best else theme.TRANSPARENT,
            hover_color=theme.PRIMARY_HOVER if best else theme.SURFACE_2,
            border_width=0 if best else 1, border_color=theme.BORDER_INPUT,
            text_color=theme.TEXT_ON_PRIMARY if best else theme.TEXT, font=theme.font(theme.FONT_SIZE_BODY),
            command=on_keep,
        )
        self._sides.append((side, keep, wrong))

        def line(label: str, value: str, color: str = theme.TEXT, mono: bool = False) -> None:
            row = ctk.CTkFrame(side, fg_color=theme.TRANSPARENT)
            row.pack(anchor="w", pady=(0, 6))
            ctk.CTkLabel(row, text=label, height=16, text_color=theme.TEXT_MUTED,
                         font=theme.font(theme.FONT_SIZE_SM)).pack(side="left")
            ctk.CTkLabel(row, text=value, height=16, text_color=color,
                         font=theme.font(theme.FONT_SIZE_SM, mono=mono)).pack(side="left")

        line("Data: ", full(photo.date) if photo.date is not None else "sem data ainda", mono=photo.date is not None)
        hint = hint_label(photo.name)
        if hint:
            label = ctk.CTkLabel(side, text=hint, height=16, anchor="w", justify="left", wraplength=_SIDE_WIDTH,
                                 text_color=theme.TEXT_MUTED, font=theme.font(theme.FONT_SIZE_SM))
            label.pack(anchor="w", pady=(0, 6))
            self._hints.append(label)  # wraps at the side column's width, which `_set_compact` changes
        text, tone = sharpness_label(photo, other)
        line("Nitidez: ", text, theme.TEXT_MUTED if tone is Tone.NEUTRAL else theme.STATUS[tone.value][0])

    # ------------------------------------------------------------------

    @property
    def names(self) -> list[str]:
        return list(self._views)

    def shows(self, name: str) -> bool:
        return name in self._views

    def show_images(self, name: str, prepared: Prepared) -> None:
        """The whole photo upright, as in the panel (R9)."""
        preview = self._views[name]
        if prepared.error:
            preview.set_text(prepared.error, theme.STATUS["error"][0])
        else:
            preview.set_image(prepared.upright)

    def close(self) -> None:
        """"Decidir depois", the X or Esc: nothing changes."""
        self._on_close()

    def destroy(self) -> None:
        self._top.unbind("<Configure>", self._follow)
        self._dialog.grab_release()
        self._dialog.destroy()
        self._backdrop.destroy()
