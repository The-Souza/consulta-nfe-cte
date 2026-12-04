from collections.abc import Callable
from datetime import date
from typing import Literal

import customtkinter as ctk

from conference.dates import mask as date_mask
from conference.dates import short
from conference.labels import Fields
from conference.nfe import nfe_mask, refuses_key
from ui import theme
from ui.icons import get_icon
from ui.widgets.flow import flow
from utils.status import Tone

Field = Literal["nfe", "date"]
_ALERT_BORDER = theme.BORDER_ALERT
_LOCKED_BORDER = theme.BANNER["info"][1]  # the system date, as in the design


def _tone_color(tone: Tone) -> str:
    return theme.TEXT_MUTED if tone is Tone.NEUTRAL else theme.STATUS[tone.value][0]


def cursor_after(mask: Callable[[str], str], text: str, position: int) -> int:
    """Where the cursor goes once `mask` rewrote `text`: after what the mask makes of the text before it, so
    editing in the middle of a field does not send it to the end (#74)."""
    return len(mask(text[:position]))


class _Input(ctk.CTkFrame):
    """A label over an entry that applies a mask while typing and hands the text over on Enter or when the focus
    moves to another widget of the window, with the origin of the value under it. The design puts the origin
    beside the label, but the panel beside the list has no room for "do sistema, não é alterada" there."""

    def __init__(self, parent, title: str, placeholder: str, apply_mask: Callable[[str], str],
                 on_commit: Callable[[str], bool], refuses_key: Callable[[str, int], bool] | None = None):
        super().__init__(parent, fg_color=theme.TRANSPARENT)
        self._mask = apply_mask
        self._on_commit = on_commit
        self._refuses_key = refuses_key
        ctk.CTkLabel(
            self, text=title, text_color=theme.TEXT_MUTED, font=theme.font(theme.FONT_SIZE_SM),
        ).pack(anchor="w")
        # No textvariable: CTkEntry shows its placeholder only without one, so the mask works on the keys.
        self.entry = ctk.CTkEntry(
            self, height=38, placeholder_text=placeholder, corner_radius=theme.RADIUS_INPUT,
            border_width=1, fg_color=theme.INPUT_BG, border_color=theme.BORDER_INPUT, text_color=theme.TEXT,
            placeholder_text_color=theme.TEXT_MUTED, font=theme.font(theme.FONT_SIZE_INPUT, mono=True),
        )
        self.entry.pack(fill="x", pady=(6, 0))
        self.origin = ctk.CTkLabel(self, text="", anchor="w", height=18, font=theme.font(theme.FONT_SIZE_XS))
        self.origin.pack(fill="x", pady=(2, 0))
        self._leave_job: str | None = None
        self._gone = False  # set on destroy
        self._drawn = ""  # the text last drawn from the photo: only a different one is applied
        self.on_unchanged: Callable[[], None] = lambda: None  # set by the fields: clears the message of this field
        self.entry.bind("<KeyPress>", self._on_key)
        self.entry.bind("<KeyRelease>", lambda _event: self._apply_mask())
        # Enter is handled by the screen (R16): it applies what is typed and confirms, once
        self.entry.bind("<FocusOut>", lambda _event: self._on_focus_out())

    def _on_focus_out(self) -> None:
        # Where the focus went is known only once Tk has moved it. A field being destroyed (Voltar with the
        # cursor in it) also loses the focus: nothing is scheduled then.
        if self._leave_job is None and not self._gone:
            self._leave_job = self.after_idle(self._left)

    def _left(self) -> None:
        self._leave_job = None
        if self._gone:
            return
        if self._focused() is None:
            # The window lost the focus (the user went to check the number in WhatsApp): a half-typed value is
            # not applied. It is when they come back and leave the field, or by commit_pending.
            return
        self.commit()

    def _focused(self):
        try:
            return self.focus_get()
        except KeyError:  # a widget Tcl made that tkinter does not know, as inside a native dialog
            return None

    def _on_key(self, event) -> str | None:
        """Refuses a key before it is typed (a zero at the start of the NF-e)."""
        if self._refuses_key is None:
            return None
        entry = self.entry._entry  # the tk entry: CTkEntry does not expose the selection
        # Typing over a selection puts the character where the selection starts
        position = entry.index("sel.first") if entry.selection_present() else entry.index("insert")
        return "break" if self._refuses_key(event.char, position) else None

    def _apply_mask(self) -> None:
        text = self.entry.get()
        masked = self._mask(text)
        if masked != text:
            position = cursor_after(self._mask, text, self.entry.index("insert"))
            self._replace(masked)
            self.entry.icursor(position)

    def _replace(self, text: str) -> None:
        self.entry.delete(0, "end")
        if text:
            self.entry.insert(0, text)
        elif self._focused() is not self.entry._entry:
            # CTkEntry starts out as focused, so an emptied field shows its placeholder only after it has had and
            # lost the focus once: show it now.
            self.entry._activate_placeholder()

    def pending(self) -> str | None:
        """The text the user typed, or None when the field is locked or still shows what was drawn. A value
        nobody edited is never applied: after a photo is read again, its old text must not overwrite the new
        reading."""
        if str(self.entry.cget("state")) != "normal":
            return None
        text = self.entry.get()
        return None if text == self._drawn else text

    def restore(self) -> None:
        """Puts back what was drawn, dropping what was typed."""
        self._replace(self._drawn)

    def commit(self, text: str | None = None) -> bool:
        """Hands the text over; False when it was refused (the view shows why). Back to what was drawn, there is
        nothing to apply, and a message left from a refused value goes away."""
        text = self.pending() if text is None else text
        if text is None:
            self.on_unchanged()
            return True
        return self._on_commit(text)

    def set_value(self, text: str, locked: bool) -> None:
        self.entry.configure(state="normal")  # a readonly CTkEntry keeps its placeholder over the new text
        if self.entry.get() != text:  # the same text is left alone, or the cursor in it jumps to the end
            self._replace(text)
        self._drawn = text
        self.entry.configure(state="readonly" if locked else "normal")

    def set_origin(self, text: str, color: str, border: str) -> None:
        self.origin.configure(text=text, text_color=color)
        self.entry.configure(border_color=border)

    def destroy(self) -> None:
        self._gone = True
        if self._leave_job is not None:
            self.after_cancel(self._leave_job)
            self._leave_job = None
        super().destroy()


class PhotoFields(ctk.CTkFrame):
    """The NF-e and the delivery date of the open photo with their origins (R11, R12), the dates already used
    in the review and the date hint from the file name (R13)."""

    def __init__(self, parent, on_nfe: Callable[[str], bool], on_date: Callable[[str], bool],
                 on_pick_date: Callable[[date], None]):
        super().__init__(parent, fg_color=theme.TRANSPARENT)
        self._on_pick_date = on_pick_date
        self._fields: Fields | None = None
        self._errors: dict[Field, str] = {}
        self._flow_job: str | None = None
        row = ctk.CTkFrame(self, fg_color=theme.TRANSPARENT)
        row.pack(fill="x")
        row.grid_columnconfigure((0, 1), weight=1, uniform="field")
        self._committing: Field | None = None  # the field whose value is being applied
        self._nfe = _Input(row, "NF-e", "Digite a NF-e", nfe_mask, lambda text: self._commit("nfe", on_nfe, text),
                           refuses_key=refuses_key)
        self._nfe.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self._date = _Input(row, "Data de entrega", "DD/MM/AAAA", date_mask,
                            lambda text: self._commit("date", on_date, text))
        self._date.grid(row=0, column=1, sticky="ew", padx=(6, 0))
        self._nfe.on_unchanged = lambda: self.clear_error("nfe")
        self._date.on_unchanged = lambda: self.clear_error("date")
        self._dates = ctk.CTkFrame(self, fg_color=theme.TRANSPARENT, height=28)
        self._dates.pack(fill="x", pady=(6, 0))
        self._dates.bind("<Configure>", lambda _event: self._schedule_flow())
        self._dates_title = ctk.CTkLabel(
            self._dates, text="Datas do lote:", text_color=theme.TEXT_MUTED, font=theme.font(theme.FONT_SIZE_SM),
        )
        self._date_items: list = [self._dates_title]
        self._shown_dates: tuple[date, ...] = ()
        self._hint = ctk.CTkLabel(
            self, text="", image=get_icon("clock", 13, theme.TEXT_MUTED), compound="left", anchor="w",
            text_color=theme.TEXT_MUTED, font=theme.font(theme.FONT_SIZE_SM),
        )

    # ------------------------------------------------------------------

    def _commit(self, field: Field, on_commit: Callable[[str], bool], text: str) -> bool:
        self._committing = field
        try:
            return on_commit(text)
        finally:
            self._committing = None

    def show(self, fields: Fields, values: bool, force: tuple[Field, ...] = ()) -> None:
        """Draws the fields of the open photo. With `values`, the entries are rewritten from the photo one by one:
        the field just applied, those with nothing typed, and those in `force` (another photo, a date button). A
        field holding typed text, or a refused value with its message, keeps it: applying one field must not wipe
        the other. A redraw of the list (`values` False) never touches them."""
        if values:
            texts: dict[Field, str] = {"nfe": fields.nfe, "date": fields.date}
            for field, text in texts.items():
                # A date the portal now has is locked whatever was typed in it (R14)
                rewrite = field in force or field == self._committing or (field == "date" and fields.date_locked)
                if rewrite or self._input(field).pending() is None:
                    self._errors.pop(field, None)
                    self._input(field).set_value(text, locked=field == "date" and fields.date_locked)
        self._fields = fields
        self._draw_origins()
        self._draw_dates(fields.batch_dates)
        if fields.hint:
            self._hint.configure(text=f"  {fields.hint}")
            self._hint.pack(fill="x", pady=(8, 0))
        else:
            self._hint.pack_forget()

    def show_error(self, field: Field, message: str) -> None:
        """A refused value: the message takes the place of the origin until a value is applied."""
        self._errors[field] = message
        self._draw_origins()

    def _draw_origins(self) -> None:
        fields = self._fields
        if fields is None:
            return
        error = theme.STATUS["error"][0]
        nfe_text, nfe_tone = fields.nfe_origin
        if "nfe" in self._errors:
            self._nfe.set_origin(self._errors["nfe"], error, error)
        else:
            self._nfe.set_origin(nfe_text, _tone_color(nfe_tone),
                                 _ALERT_BORDER if fields.nfe_alert else theme.BORDER_INPUT)
        date_text, date_tone = fields.date_origin
        if "date" in self._errors:
            self._date.set_origin(self._errors["date"], error, error)
        else:
            self._date.set_origin(date_text, _tone_color(date_tone),
                                  _LOCKED_BORDER if fields.date_locked else theme.BORDER_INPUT)

    def _draw_dates(self, dates: tuple[date, ...]) -> None:
        wanted = [f"{key}  {short(value)}" for key, value in enumerate(dates, start=1)]
        # The dates, not the labels: two dates a year apart read the same "14/11" (rebuilding on every redraw
        # would flicker).
        if dates != self._shown_dates:
            self._shown_dates = dates
            for item in self._date_items[1:]:
                item.destroy()
            self._date_items = [self._dates_title, *(
                ctk.CTkButton(
                    self._dates, text=text, width=0, height=28, corner_radius=6, border_width=1,
                    fg_color=theme.TRANSPARENT, hover_color=theme.SURFACE_2, border_color=theme.BORDER_INPUT,
                    text_color=theme.TEXT, font=theme.font(theme.FONT_SIZE_SM, mono=True),
                    command=lambda v=value: self._on_pick_date(v),
                )
                for text, value in zip(wanted, dates)
            )]
            # A new button gets its size only once drawn: lay the line out again then, or they pile up.
            for button in self._date_items[1:]:
                button.bind("<Configure>", lambda _event: self._schedule_flow(), add="+")
            self._schedule_flow()
        locked = self._fields is not None and self._fields.date_locked
        for button in self._date_items[1:]:
            button.configure(state="disabled" if locked else "normal")

    def _schedule_flow(self) -> None:
        if self._flow_job is None:
            self._flow_job = self.after_idle(self._flow)

    def _flow(self) -> None:
        self._flow_job = None
        flow(self._dates, self._date_items, theme.SPACE_XS)

    def clear(self) -> None:
        self._fields = None
        self._errors.clear()
        self._nfe.set_value("", locked=True)
        self._date.set_value("", locked=True)
        self._nfe.set_origin("", theme.TEXT_MUTED, theme.BORDER_INPUT)
        self._date.set_origin("", theme.TEXT_MUTED, theme.BORDER_INPUT)
        self._draw_dates(())
        self._hint.pack_forget()

    def commit_pending(self, only: tuple[Field, ...] = ("nfe", "date")) -> bool:
        """Applies what is typed in the fields, before anything redraws them (another photo, a date button).
        Both are read first: applying one redraws the fields, which would overwrite the other. False when a
        value was refused: its message stays and the cursor goes to that field, so it is not lost unseen."""
        typed = {field: self._input(field).pending() for field in only}
        refused = {}
        for field, text in typed.items():
            # Nothing typed (None) is never refused
            if not self._input(field).commit(text) and text is not None:
                refused[field] = (text, self._errors.get(field, ""))
        # A value applied in the other field redraws both from the photo: put each refused text and its message
        # back, so neither is lost unseen.
        for field, (text, message) in refused.items():
            self._input(field)._replace(text)
            self.show_error(field, message)
        if refused:
            self.focus_field(next(iter(refused)))
        return not refused

    def _input(self, field: Field) -> "_Input":
        return self._nfe if field == "nfe" else self._date

    def restore(self, field: Field) -> None:
        self._input(field).restore()
        self.clear_error(field)

    def clear_error(self, field: Field) -> None:
        if self._errors.pop(field, None) is not None:
            self._draw_origins()

    def focused_field(self) -> Field | None:
        """The field with the cursor: there the keys type instead of being shortcuts (R16)."""
        focused = self._nfe._focused()
        for field in ("nfe", "date"):
            if focused is self._input(field).entry._entry:
                return field
        return None

    def focus_field(self, field: Field) -> None:
        self._input(field).entry.focus_set()

    def destroy(self) -> None:
        if self._flow_job is not None:
            self.after_cancel(self._flow_job)
            self._flow_job = None
        super().destroy()
