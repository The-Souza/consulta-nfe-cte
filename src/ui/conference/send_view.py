"""The send step (R7–R9 of Etapa 7): the header with the overall progress and Pausar/Continuar, one card per
delivery date on the left, the table of the selected date on the right and, at the end, what to do next.

It only draws a SendRun: the conference screen runs the worker and calls `refresh` after each result."""

import tkinter
from functools import partial
from tkinter import ttk
from typing import Callable

import customtkinter as ctk

from conference.send_labels import back_text, fail_text, headline, subline, totals_text
from conference.send_run import Phase, SendRun
from ui import theme
from ui.icons import get_icon
from ui.widgets.results_table import STYLE, Column, configure_style, scaled
from ui.widgets.scrollbar import hide_frame_scrollbar_when_idle, hide_when_idle, use_theme_width
from utils.status import Tone

_CARDS_WIDTH = 360  # as in the design: up to about the end of the second step
# (id, heading, width, anchor, stretch)
_COLUMNS: list[Column] = [
    ("n",      "Nº",        40,  "center", False),
    ("nfe",    "NF-E",      100, "w",      False),
    ("result", "RESULTADO", 150, "w",      False),
    ("detail", "DETALHE",   200, "w",      True),
]
_HEADING_PAD_Y = 10


class _DateCard(ctk.CTkFrame):
    """One delivery date: its state, a bar and how many photos; clicking it shows its table."""

    def __init__(self, parent, on_pick: Callable[[], None]):
        super().__init__(parent, fg_color=theme.SURFACE, corner_radius=10, border_width=1, border_color=theme.BORDER)
        top = ctk.CTkFrame(self, fg_color=theme.TRANSPARENT)
        top.pack(fill="x", padx=14, pady=(12, 0))
        self._dot = ctk.CTkFrame(top, width=9, height=9, corner_radius=5, fg_color=theme.BORDER_INPUT)
        self._dot.pack(side="left", padx=(0, theme.SPACE_SM))
        self._day = ctk.CTkLabel(top, text="", height=18, text_color=theme.TEXT,
                                 font=theme.font(theme.FONT_SIZE_BODY, "bold", mono=True))
        self._day.pack(side="left")
        self._state = ctk.CTkLabel(top, text="", height=18, font=theme.font(theme.FONT_SIZE_SM))
        self._state.pack(side="right")
        # The track in the border color: it shows on the selected card's background too
        self._bar = ctk.CTkProgressBar(self, height=5, corner_radius=3, fg_color=theme.BORDER,
                                       progress_color=theme.PROGRESS)
        self._bar.pack(fill="x", padx=14, pady=(theme.SPACE_SM, 0))
        self._detail = ctk.CTkLabel(self, text="", height=16, anchor="w", text_color=theme.TEXT_MUTED,
                                    font=theme.font(theme.FONT_SIZE_SM))
        self._detail.pack(fill="x", padx=14, pady=(theme.SPACE_SM, 12))
        for widget in (self, top, self._dot, self._day, self._state, self._bar, self._detail):
            widget.bind("<Button-1>", lambda *_: on_pick(), add="+")

    def show(self, card, selected: bool) -> None:
        # A date with failures in the orange of the design, the same in the dot, the text and the bar
        color = theme.STATUS[Tone.CONNECTION.value if card.tone is Tone.WARNING else card.tone.value][0]
        background = theme.SURFACE_2 if selected else theme.SURFACE
        self.configure(border_color=theme.SELECTED_BORDER if selected else theme.BORDER, fg_color=background)
        self._dot.configure(fg_color=theme.BORDER_INPUT if card.tone is Tone.NEUTRAL else color)
        self._day.configure(text=card.day)
        self._state.configure(text=card.state, text_color=theme.TEXT_MUTED if card.tone is Tone.NEUTRAL else color)
        # CTk draws an empty bar's round end as a dot: nothing done, nothing drawn
        bar = theme.PROGRESS if card.tone in (Tone.OK, Tone.INFO) else color
        self._bar.configure(progress_color=bar if card.done else self._bar.cget("fg_color"))
        self._bar.set(card.done / card.total if card.total else 0)
        self._detail.configure(text=card.detail)


class SendView(ctk.CTkFrame):
    def __init__(self, parent, on_pause: Callable[[], None], on_resume: Callable[[], None],
                 on_retry: Callable[[], None], on_open_sent: Callable[[], None],
                 on_back: Callable[[], None], on_new_batch: Callable[[], None]):
        super().__init__(parent, fg_color=theme.TRANSPARENT)
        self._on_pause, self._on_resume = on_pause, on_resume
        self._run: SendRun | None = None
        self._phase = Phase.RUNNING
        self._cards: list[_DateCard] = []
        self._selected = 0
        self._follow = True  # the selected date follows the send until the user picks one (R7)
        self._build_header()
        self._build_footer(on_retry, on_open_sent, on_back, on_new_batch)
        self._body = ctk.CTkFrame(self, fg_color=theme.TRANSPARENT)
        self._body.pack(fill="both", expand=True, pady=(theme.SPACE_LG, 0))
        self._build_cards(self._body)
        self._build_table(self._body)

    # ------------------------------------------------------------------

    def _build_header(self) -> None:
        """As in the design: the icon in a column of its own at the left; beside it the headline with the
        counter, the bar and the totals; Pausar at the right."""
        card = ctk.CTkFrame(self, fg_color=theme.SURFACE, corner_radius=theme.RADIUS_CARD, border_width=1,
                            border_color=theme.BORDER)
        card.pack(fill="x")
        row = ctk.CTkFrame(card, fg_color=theme.TRANSPARENT)
        row.pack(fill="x", padx=20, pady=18)
        self._icon = ctk.CTkLabel(row, text="", width=48, height=48, corner_radius=12)
        self._icon.pack(side="left", padx=(0, 20))
        self._pause = ctk.CTkButton(
            row, text="Pausar", width=110, height=36, corner_radius=theme.RADIUS_INPUT, fg_color=theme.TRANSPARENT,
            hover_color=theme.SURFACE_2, border_width=1, border_color=theme.BORDER_INPUT, text_color=theme.TEXT,
            text_color_disabled=theme.TEXT_MUTED, font=theme.font(theme.FONT_SIZE_INPUT), command=self._toggle_pause,
        )
        self._pause.pack(side="right", padx=(20, 0))
        texts = self._texts = ctk.CTkFrame(row, fg_color=theme.TRANSPARENT)
        texts.pack(side="left", fill="x", expand=True)
        top = ctk.CTkFrame(texts, fg_color=theme.TRANSPARENT)
        top.pack(fill="x")
        self._counter = ctk.CTkLabel(top, text="", height=24, text_color=theme.TEXT_MUTED,
                                     font=theme.font(theme.FONT_SIZE_SM, mono=True))
        self._counter.pack(side="right")
        self._headline = ctk.CTkLabel(top, text="", anchor="w", height=24, text_color=theme.TEXT,
                                      font=theme.font(17, "bold"))
        self._headline.pack(side="left", fill="x", expand=True)
        self._bar = ctk.CTkProgressBar(texts, height=8, corner_radius=4, fg_color=theme.SURFACE_2)
        self._bar.pack(fill="x", pady=(theme.SPACE_SM, 0))
        bottom = ctk.CTkFrame(texts, fg_color=theme.TRANSPARENT)
        bottom.pack(fill="x", pady=(theme.SPACE_SM, 0))
        self._totals = ctk.CTkLabel(bottom, text="", anchor="w", height=18, text_color=theme.TEXT_MUTED,
                                    font=theme.font(theme.FONT_SIZE_SM))
        self._totals.pack(side="left")
        self._subline = ctk.CTkLabel(bottom, text="", anchor="w", height=18, text_color=theme.TEXT_MUTED,
                                     font=theme.font(theme.FONT_SIZE_SM))
        self._subline.pack(side="left", fill="x", expand=True, padx=(theme.SPACE_LG, 0))

    def _build_footer(self, on_retry, on_open_sent, on_back, on_new_batch) -> None:
        # Its room is kept from the start, at the height of its buttons: the table does not shrink when the
        # buttons show up at the end (R9). Packed before the body, so a short window squeezes the table instead.
        self._footer = ctk.CTkFrame(self, fg_color=theme.TRANSPARENT, height=38)
        self._footer.pack(fill="x", side="bottom", pady=(theme.SPACE_LG, 0))
        self._footer.pack_propagate(False)

        def button(text: str, command: Callable[[], None], primary: bool = False) -> ctk.CTkButton:
            return ctk.CTkButton(
                self._footer, text=text, width=0, height=38, corner_radius=theme.RADIUS_INPUT,
                fg_color=theme.PRIMARY if primary else theme.TRANSPARENT,
                hover_color=theme.PRIMARY_HOVER if primary else theme.SURFACE_2, border_width=0 if primary else 1,
                border_color=theme.BORDER_INPUT, text_color=theme.TEXT_ON_PRIMARY if primary else theme.TEXT,
                font=theme.font(theme.FONT_SIZE_INPUT, "bold" if primary else "normal"), command=command,
            )

        self._new_batch = button("Novo lote", on_new_batch, primary=True)
        self._back = button("", on_back)
        self._open_sent = button("Abrir pasta enviados", on_open_sent)
        # The failures in an orange box, with "Tentar de novo" inside it, as in the design
        strong, background = theme.STATUS["connection"]
        soft, line, _ = theme.BANNER["connection"]
        self._failed = ctk.CTkFrame(self._footer, height=38, corner_radius=theme.RADIUS_INPUT, border_width=1,
                                    fg_color=background, border_color=line)
        self._failed_text = ctk.CTkLabel(self._failed, text="", anchor="w", height=20, text_color=soft,
                                         font=theme.font(theme.FONT_SIZE_BODY))
        self._failed_text.pack(side="left", padx=(12, 0), pady=8)
        self._retry = ctk.CTkButton(
            self._failed, text="Tentar de novo", width=0, height=28, corner_radius=theme.RADIUS_INPUT - 2,
            fg_color=strong, hover_color=soft, text_color=theme.BG, font=theme.font(theme.FONT_SIZE_SM, "bold"),
            command=on_retry,
        )

    def _build_cards(self, body) -> None:
        column = ctk.CTkFrame(body, fg_color=theme.TRANSPARENT, width=_CARDS_WIDTH)
        column.pack(side="left", fill="y")
        column.pack_propagate(False)
        ctk.CTkLabel(column, text="Um envio por data de entrega", anchor="w", height=18, text_color=theme.TEXT_LABEL,
                     font=theme.font(theme.FONT_SIZE_SM, "bold")).pack(fill="x", pady=(0, theme.SPACE_SM))
        # No corner radius: CTk pads the content by it, and the cards would not line up with the title above
        self._card_list = ctk.CTkScrollableFrame(
            column, fg_color=theme.TRANSPARENT, corner_radius=0, border_width=0,
            scrollbar_button_color=theme.SCROLLBAR_BUTTON,
            scrollbar_button_hover_color=theme.SCROLLBAR_BUTTON_HOVER,
        )
        self._card_list.pack(fill="both", expand=True)
        hide_frame_scrollbar_when_idle(self._card_list)
        use_theme_width(self._card_list)

    def _build_table(self, body) -> None:
        card = ctk.CTkFrame(body, fg_color=theme.SURFACE, corner_radius=theme.RADIUS_CARD, border_width=1,
                            border_color=theme.BORDER)
        # The cards' scrollbar keeps its width even when idle: with it, the gap is the design's 16 px
        card.pack(side="left", fill="both", expand=True, padx=(theme.SPACE_XS, 0))
        self._table_title = ctk.CTkLabel(card, text="", anchor="w", height=20, text_color=theme.TEXT,
                                         font=theme.font(theme.FONT_SIZE_BODY, "bold"))
        self._table_title.pack(fill="x", padx=theme.SPACE_LG, pady=(14, 6))
        inner = ctk.CTkFrame(card, fg_color=theme.SURFACE, corner_radius=0)
        inner.pack(fill="both", expand=True, padx=1, pady=(0, theme.SPACE_SM))
        self._fonts = configure_style(self)
        self._tree = ttk.Treeview(inner, columns=[c[0] for c in _COLUMNS], show="headings", style=STYLE,
                                  selectmode="none", takefocus=False)
        for col, heading, width, anchor, stretch in _COLUMNS:
            self._tree.heading(col, text=heading, anchor=anchor)
            self._tree.column(col, width=scaled(self, width), minwidth=scaled(self, 40), anchor=anchor,
                              stretch=stretch)
        self._tree.tag_configure("odd", background=theme.SURFACE_2)
        self._tree.tag_configure("current", background=theme.STATUS["info"][1])
        for tone in Tone:
            self._tree.tag_configure(tone.value, foreground=theme.STATUS[tone.value][0])
        # ttk only widens a stretching column: DETALHE gives the width back when the window narrows
        fixed = scaled(self, sum(width for _, _, width, _, stretch in _COLUMNS if not stretch))
        self._tree.bind("<Configure>", lambda event: self._tree.column(
            "detail", width=max(event.width - fixed, scaled(self, 80))), add="+")
        scrollbar = ctk.CTkScrollbar(
            inner, command=self._tree.yview, width=theme.SCROLLBAR_WIDTH, fg_color=theme.TRANSPARENT,
            button_color=theme.SCROLLBAR_BUTTON, button_hover_color=theme.SCROLLBAR_BUTTON_HOVER,
        )
        self._tree.configure(yscrollcommand=hide_when_idle(scrollbar))
        heading_height = self._fonts[1].metrics("linespace") + 2 * scaled(self, _HEADING_PAD_Y)
        scaling = ctk.ScalingTracker.get_widget_scaling(self)
        scrollbar.pack(side="right", fill="y", padx=(0, 2), pady=((heading_height + 1) / scaling, 2))
        self._tree.pack(side="left", fill="both", expand=True)
        tkinter.Frame(inner, height=1, bg=theme.BORDER, bd=0, highlightthickness=0).place(
            x=0, y=heading_height, relwidth=1,
        )

    # ------------------------------------------------------------------

    def start(self, run: SendRun) -> None:
        """A new send: the cards are made once, the dates do not change while it runs."""
        self._run = run
        for card in self._cards:
            card.destroy()
        self._cards = []
        for index in range(run.dates):
            card = _DateCard(self._card_list, on_pick=partial(self._pick, index))
            card.pack(fill="x", pady=(0, theme.SPACE_SM))
            self._cards.append(card)
        self._selected = 0
        self._follow = True

    def follow(self) -> None:
        """"Tentar de novo": the selected date follows the send again."""
        self._follow = True

    def _pick(self, index: int) -> None:
        self._follow = False
        self._selected = index
        self._draw_cards()
        self._draw_table()

    def _toggle_pause(self) -> None:
        if self._phase is Phase.RUNNING:
            self._on_pause()
        elif self._phase is Phase.PAUSED:
            self._on_resume()

    def refresh(self, phase: Phase, remaining: int, has_sent_folder: bool, pending: int) -> None:
        """`remaining`: photos still in the review; `pending`: those not ready (R9)."""
        run = self._run
        if run is None:
            return
        self._phase = phase
        if self._follow and run.current_group is not None:
            self._selected = run.current_group
        sent, approved, failed = run.totals()
        done = phase in (Phase.DONE, Phase.STOPPED)
        tone, icon = {Phase.DONE: (Tone.OK, "check"), Phase.STOPPED: (Tone.ERROR, "x")}.get(phase, (Tone.INFO, "upload"))
        text_color, bg_color = theme.STATUS[tone.value]
        self._icon.configure(fg_color=bg_color, image=get_icon(icon, 22, text_color))
        self._headline.configure(text=headline(phase, failed))
        self._subline.configure(text=subline(phase, remaining) or "")
        self._counter.configure(text=f"{run.finished} / {run.total}")
        self._bar.configure(progress_color=theme.PROGRESS if phase is Phase.DONE else theme.STATUS[tone.value][0])
        self._bar.set(run.finished / run.total if run.total else 0)
        self._totals.configure(text=totals_text(sent, approved, failed))
        if done:
            self._pause.pack_forget()
        else:
            if not self._pause.winfo_ismapped():
                self._pause.pack(side="right", padx=(20, 0), before=self._texts)
            self._pause.configure(text="Continuar" if phase is Phase.PAUSED else "Pausar",
                                  state="disabled" if phase is Phase.PAUSING else "normal")
        self._draw_cards()
        self._draw_table()
        self._draw_footer(done, run, has_sent_folder, pending, remaining)

    def _draw_cards(self) -> None:
        run = self._run
        if run is None:
            return
        for index, card in enumerate(self._cards):
            card.show(run.card(index, self._phase), index == self._selected)

    def _draw_table(self) -> None:
        run = self._run
        if run is None:
            return
        card = run.card(self._selected, self._phase)
        self._table_title.configure(text=f"Entrega de {card.day} · {card.detail.split(' · ')[0]}")
        top = self._tree.yview()[0]
        self._tree.delete(*self._tree.get_children())
        current = None
        for index, row in enumerate(run.rows(self._selected, self._phase)):
            background = "current" if row.current else "odd" if index % 2 else "even"
            iid = self._tree.insert("", "end", values=(row.n, row.nfe, row.label, row.detail),
                                    tags=(background, row.tone.value))
            if row.current:
                current = iid
        self._tree.yview_moveto(top)
        if current is not None and self._follow:
            self._tree.see(current)

    def _draw_footer(self, done: bool, run: SendRun, has_sent_folder: bool, pending: int, remaining: int) -> None:
        for widget in (self._new_batch, self._back, self._open_sent, self._retry, self._failed):
            widget.pack_forget()
        if not done:
            return
        self._new_batch.pack(side="right")
        # Back whenever photos stayed in the review: the pending ones, or only the failures
        if remaining:
            self._back.configure(text=back_text(pending))
            self._back.pack(side="right", padx=(0, theme.SPACE_SM))
        if has_sent_folder:
            self._open_sent.pack(side="right", padx=(0, theme.SPACE_SM))
        text = fail_text(run.failed_nfes())
        if text:
            self._failed_text.configure(text=text)
            self._failed.pack(side="left")
            # pack(), not pack_configure(): only the CTk pack() applies the Windows zoom to the padding. Every
            # option goes in the call: CTk keeps only the last call to apply it again when the zoom changes.
            self._failed_text.pack(side="left", padx=(12, 0) if run.can_retry else 12, pady=8)
            if run.can_retry:
                self._retry.pack(side="left", padx=(10, 5))
