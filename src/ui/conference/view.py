import dataclasses
import logging
import math
import os
import threading
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path
from tkinter import filedialog
from typing import Callable

import customtkinter as ctk

import local_config
from conference import progress
from conference.batch import Batch, Chip, DuplicateUnresolved, MissingField, neighbors, reloaded, step_from
from conference.compare import duplicate_notice
from conference.folders import WorkFolder, snapshot
from conference.dates import DateError, full, parse_date
from conference.labels import (
    chip_tone,
    confirm_result_message,
    date_result_message,
    fields_of,
    panel_title,
    position_label,
)
from conference.keys import Confirm, PickDate, Step, Undo, key_action
from conference.lookup import apply_answer, system_notice, to_check
from conference.nfe import NfeError, parse_nfe
from conference.photo import LastSend, Photo
from conference.send import Result, already_sent, groups, send_items
from conference.send_labels import panel_notice, sent_notice
from conference.send_run import Phase, SendRun
from ui import theme
from ui.conference.batch_bar import BatchBar
from ui.conference.bottom_bar import BottomBar
from ui.conference.compare import CompareDialog
from ui.conference.empty_state import EmptyState
from ui.conference.photo_list import PhotoList
from ui.conference.photo_fields import Field
from ui.conference.photo_panel import PhotoPanel
from ui.conference.send_summary import SendSummary
from ui.conference.send_view import SendView
from ui.conference.steps import Steps
from ui.conference.stop_send import StopSend
from ui.icons import get_icon
from ui.widgets.banner import Banner
from ui.widgets.buttons import restore_button, show_cancel
from ui.widgets.filter_chips import FilterChips
from ui.widgets.topbar import make_topbar
from ui.workers.images import ImageWorker, Prepared
from ui.workers.load import LoadWorker
from ui.workers.portal import PortalWorker
from ui.workers.send import SendWorker
from utils.status import Tone

logger = logging.getLogger(__name__)

_LIST_WIDTH = 520  # the list beside the photo panel, as in the design
_NARROW_LIST_WIDTH = 420
_PANEL_MIN_WIDTH = 600  # the panel with the full date crop and the two fields side by side
_RENDER_INTERVAL_MS = 250
_SAVE_DELAY_MS = 500
_PHOTO_TYPES = [("Fotos", "*.jpg *.jpeg *.png")]
_EMPTY_LIST = "Nenhuma foto nesta pasta. Use “Adicionar fotos” ou jogue as fotos nela."
_READING = "Lendo as fotos…"
_CANCELLED_LIST = "Leitura cancelada."
_CANCELLED = "Leitura cancelada. As fotos que faltaram são lidas ao abrir o Upload de novo."
_OCR_MISSING = (
    "O OCR não está disponível: as fotos sem QR legível ficaram como “Não lida”. Confira a instalação do Tesseract."
)
_SAVE_FAILED = "Não foi possível salvar o andamento da conferência agora. Ele é salvo de novo na próxima mudança."
_SWITCH_BLOCKED = (
    "Não foi possível salvar o andamento desta pasta, então a pasta não foi trocada. Tente de novo em instantes."
)
_COPY_FAILED = "Não foi possível copiar as fotos para a pasta."
_DISCARD_FAILED = (
    "Não foi possível mover a foto para descartadas. Feche o programa que está com ela aberta e tente de novo."
)
_SESSION_LOST = "Sessão expirada. Saia e entre de novo."  # as on the other screens
# Modifier bits of a Tk key event on Windows: with them a key belongs to another shortcut, not the review's
_CONTROL = 0x4
_ALT = 0x20000


def _prepared(root: Path) -> WorkFolder | str:
    """The work folder with its subfolders created, or what to tell the user."""
    if not root.is_dir():
        return f"A pasta {root} não foi encontrada. Selecione a pasta de novo."
    work = WorkFolder(root)
    try:
        work.ensure()
    except OSError:
        logger.warning("Could not prepare the work folder %s", root, exc_info=True)
        return f"Não foi possível usar a pasta {root}. Selecione outra pasta."
    return work


_HEADER_HEIGHT = 32  # the steps' row: the height of its buttons


def _ghost_button(parent, icon: str, command: Callable[[], None], mono: bool = False) -> ctk.CTkButton:
    return ctk.CTkButton(
        parent, text="", image=get_icon(icon, 15, theme.TEXT_MUTED), compound="left", width=0, height=_HEADER_HEIGHT,
        corner_radius=theme.RADIUS_INPUT, fg_color=theme.SURFACE, hover_color=theme.SURFACE_2, border_width=1,
        border_color=theme.BORDER, text_color=theme.TEXT, text_color_disabled=theme.TEXT_MUTED,
        font=theme.font(theme.FONT_SIZE_BODY, mono=mono), command=command,
    )


class ConferenceView(ctk.CTkFrame):
    """The new upload screen: load the photos of the work folder and review them (Etapa 6)."""

    def __init__(self, parent, user_name: str, on_logout: Callable[[], None], on_back: Callable[[], None] | None,
                 session=None, relogin: Callable[[], object] | None = None):
        super().__init__(parent, fg_color=theme.BG, corner_radius=0)
        self._session = session
        self._relogin = relogin
        # One per work folder (R14): the invoices go to the portal in the background. None without a session.
        self._portal: PortalWorker | None = None
        self._work: WorkFolder | None = None
        self._batch = Batch()
        self._loading = False
        self._replace = True  # the running load reads the whole folder (not only added photos)
        self._stop: threading.Event | None = None
        self._snapshot: dict[str, tuple[int, int]] = {}  # the folder as of the last finished load
        self._load_snapshot: dict[str, tuple[int, int]] = {}  # the folder as the running load listed it
        self._added: list[Path] = []
        self._listed: list[str] = []  # the files the running load reads, by name
        self._pending: set[str] = set()  # photos on screen whose changed file is being read again
        self._confirmed_before: set[str] = set()  # photos confirmed when the running reload copied them
        self._away = False  # the window lost the focus to another app: getting it back reloads the folder
        self._away_job: str | None = None  # the check of whether the focus left the window, after a FocusOut
        self._render_job: str | None = None
        self._save_job: str | None = None
        self._dirty = False  # photos changed since the last save
        self._add_style: dict = {}
        # Set on Voltar/Sair: worker callbacks already queued must not touch the gone widgets nor save again.
        self._destroyed = False
        self._cancelled = False  # the last load was stopped by Cancelar
        self._chip = Chip.ALL
        self._checked: set[str] = set()  # names of the selected photos, across filters (R8)
        self._result_notice: str | None = None  # the result of the last batch action, while it is shown
        self._current: str | None = None  # the photo open in the panel
        self._images: ImageWorker | None = None  # one per work folder, stopped when it changes or on leaving
        self._compare: CompareDialog | None = None  # "Comparar as duas", while open (R19)
        self._summary: SendSummary | None = None  # the summary before sending, while open (R1 of Etapa 7)
        self._run: SendRun | None = None  # the send on screen (step 3), from "Enviar" until Voltar / Novo lote
        self._sender: SendWorker | None = None  # while it runs
        self._phase = Phase.RUNNING
        self._summary_groups: list = []  # the groups the open summary shows
        self._sent_index: dict[int, date] = {}  # invoices already filed (R2): read with the folder, on the summary and after a send
        self._session_lost = False  # by the send: the dead session is not used again until a new login
        self._stop_dialog: StopSend | None = None  # "Parar o envio e sair?", while open (D5)
        self._exit: Callable[[], None] | None = None  # where "Parar e sair" goes once the invoice under way ends
        make_topbar(self, "Upload de canhotos", user_name, lambda: self._leave(on_logout),
                    on_back=(lambda: self._leave(on_back)) if on_back else None)
        main = ctk.CTkFrame(self, fg_color=theme.TRANSPARENT)
        main.pack(fill="both", expand=True, padx=20, pady=(18, theme.SPACE_LG))
        self._build_header(main)
        self.banner = Banner(main, theme.BG, rounded=True)
        self.banner.pack(fill="x", pady=(0, theme.SPACE_SM))
        self.bottom = BottomBar(main, on_send=self._open_summary)
        self.bottom.pack(side="bottom", fill="x")
        self.empty = EmptyState(main, on_pick=self._pick_folder)
        # Step 3, in place of the review while a send is on screen
        self.send_view = SendView(
            main, on_pause=self._pause_send, on_resume=self._resume_send, on_retry=self._retry_send,
            on_open_sent=self._open_sent_folder, on_back=self._back_to_review, on_new_batch=self._new_batch,
        )
        # The list on the left, at a fixed width as in the design, and the open photo on the right. On a narrow
        # window the list gives up some width, or the panel's fields would be cut (#81)
        self.content = ctk.CTkFrame(main, fg_color=theme.TRANSPARENT)
        # Above the list and the photo, in a row of their own as in the Consulta: inside the list card they took
        # two lines of its height
        self.chips = FilterChips(
            self.content, on_pick=self._on_chip, chips=[(chip.name, chip.label) for chip in Chip],
            dots={chip.name: tone for chip in Chip if (tone := chip_tone(chip)) is not None},
        )
        self.chips.pack(side="top", fill="x", pady=(0, theme.SPACE_MD))
        self.card = ctk.CTkFrame(
            self.content, width=_LIST_WIDTH, fg_color=theme.SURFACE, border_color=theme.BORDER, border_width=1,
            corner_radius=theme.RADIUS_CARD,
        )
        self.card.pack(side="left", fill="y")
        self.card.pack_propagate(False)
        self.content.bind("<Configure>", lambda event: self._fit_list(event.width), add="+")
        self.panel = PhotoPanel(
            self.content, on_previous=lambda: self._step(-1), on_next=lambda: self._step(1),
            on_nfe=self._commit_nfe, on_date=self._commit_date, on_pick_date=self._pick_date,
            on_confirm=self._confirm_current, on_discard=self._discard_current, on_compare=self._open_compare,
        )
        self.panel.pack(side="left", fill="both", expand=True, padx=(theme.SPACE_LG, 0))
        # Packed above the list only while photos are selected
        self.batch_bar = BatchBar(
            self.card, on_apply=self._apply_date, on_confirm=self._confirm_checked, on_clear=self._clear_checked,
        )
        self.list = PhotoList(
            self.card, on_toggle=self._toggle, on_toggle_all=self._toggle_all, on_open=self._open_photo,
        )
        # The top margin keeps the headings off the card's rounded border, now that the chips left the card
        self.list.pack(fill="both", expand=True, padx=1, pady=theme.SPACE_SM)
        # Photos dropped in the folder through the Explorer show up when the window gets the focus back. Focus
        # moving between the fields inside the window does not count (#47).
        self._top = self.winfo_toplevel()
        self._focus_bindings = {
            "<FocusIn>": self._top.bind("<FocusIn>", self._on_focus_in, add="+"),
            "<FocusOut>": self._top.bind("<FocusOut>", self._on_focus_out, add="+"),
            # The keyboard of the review (R16); unbound with the others when the screen is left
            "<KeyPress>": self._top.bind("<KeyPress>", self._on_key, add="+"),
            "<KeyRelease>": self._top.bind("<KeyRelease>", self._on_key_release, add="+"),
        }
        # Closing the window during a send asks first, as Voltar and Sair do (D5); given back on leaving the screen
        self._top.protocol("WM_DELETE_WINDOW", lambda: self._leave(self._top.destroy))
        self._enter_held = False  # an Enter that already confirmed, until the key is released
        self._open(local_config.work_folder())

    def _build_header(self, main: ctk.CTkFrame) -> None:
        # At the height of the buttons from the start: they are packed only once a folder opens, and the row
        # growing then redrew the steps one frame with their top border cut (R12 of the Etapa 7)
        row = ctk.CTkFrame(main, fg_color=theme.TRANSPARENT, height=_HEADER_HEIGHT)
        row.pack(fill="x", pady=(0, 14))
        row.pack_propagate(False)
        self.steps = Steps(row)
        self.steps.pack(side="left")
        # Packed only with a work folder (D2): the folder (clicking changes it) and "Adicionar fotos" (D3)
        self.btn_add = _ghost_button(row, "plus", self._add_photos)
        self.btn_add.configure(text="Adicionar fotos")
        # Fixed at the width of "Adicionar fotos", which holds "Cancelar" too: CTk draws a button's new text a few
        # frames before resizing it, and the swap after a read showed the two texts on top of each other
        self.btn_add.update_idletasks()
        self.btn_add.configure(
            # Rounded up: rounded down, CTk scales it back to a canvas a pixel narrower than the text at 150%
            width=math.ceil(self.btn_add.winfo_reqwidth() / ctk.ScalingTracker.get_widget_scaling(self.btn_add)),
        )
        self.btn_folder = _ghost_button(row, "folder", self._pick_folder, mono=True)

    # ------------------------------------------------------------------
    # WORK FOLDER
    # ------------------------------------------------------------------

    def _open(self, root: Path | None) -> None:
        if root is None:
            self._show_empty(None)
            return
        work = _prepared(root)
        if isinstance(work, str):
            self._show_empty(work)
            return
        self._show_folder(work)

    def _pick_folder(self) -> None:
        if self._loading:
            return
        # What is typed belongs to the previous folder's photo: applied before switching, and a refused value
        # keeps the folder open with its message, as when opening another photo.
        if self._current is not None and not self.panel.fields.commit_pending():
            return
        current = self._work.root if self._work else None
        picked = filedialog.askdirectory(
            parent=self, title="Selecionar a pasta dos canhotos",
            initialdir=str(current) if current and current.is_dir() else None,
        )
        if not picked:
            return
        root = Path(picked)
        work = _prepared(root)
        if isinstance(work, str):
            # A folder that does not work is never saved, and the one already open stays on screen.
            if self._work is None:
                self._show_empty(work)
            else:
                self.banner.show(Tone.WARNING, work)
            return
        self._save()  # what was reviewed in the previous folder
        if self._dirty:
            # It could not be saved: switching now would lose it. The user tries again in a moment.
            self.banner.show(Tone.WARNING, _SWITCH_BLOCKED)
            return
        try:
            local_config.set_work_folder(root)
        except OSError:
            # The folder still works for now; it is asked again next time.
            logger.warning("Could not save the work folder %s", root, exc_info=True)
        self._show_folder(work)

    def _show_empty(self, notice: str | None) -> None:
        self._work = None
        self.banner.hide()
        self.steps.set_active(1)
        self.btn_add.pack_forget()
        self.btn_folder.pack_forget()
        self.content.pack_forget()
        self.empty.set_notice(notice)
        self.empty.pack(fill="both", expand=True, pady=(0, 14))
        self.bottom.update_summary(self._batch.summary(), can_send=False)

    def _show_folder(self, work: WorkFolder) -> None:
        self._work = work
        self._batch = Batch()
        self._snapshot = {}
        self._chip = Chip.ALL
        self.chips.set_active(Chip.ALL.name)
        self._checked.clear()
        self._current = None
        self.panel.clear()
        if self._images is not None:
            self._images.stop()
        self._images = ImageWorker(after_fn=self.after, on_ready=self._on_images)
        self._images.start()
        self._start_portal()
        # A failed save of the previous folder must not carry over: saving the still empty batch would wipe
        # this folder's progress.
        self._dirty = False
        if self._save_job is not None:
            self.after_cancel(self._save_job)
            self._save_job = None
        self.banner.hide()
        self.steps.set_active(2)
        self.btn_add.pack(side="right")
        self.btn_folder.pack(side="right", padx=(0, theme.SPACE_SM))
        self.empty.pack_forget()
        self.content.pack(fill="both", expand=True, pady=(0, 14))
        self._read_folder(progress.load(work.inputs_dir))

    def _start_portal(self) -> None:
        """A new worker for the invoice checks (R14); none without a session, or with one already lost."""
        if self._portal is not None:
            self._portal.stop()
            self._portal = None
        if self._session is not None and self._relogin is not None and not self._session_lost:
            self._portal = PortalWorker(
                self._session, self._relogin, after_fn=self.after, on_result=self._on_answer,
                on_session_lost=self._on_session_lost,
            )
            self._portal.start()

    def _read_sent_index(self) -> None:
        assert self._work is not None  # read only with a folder open
        try:
            self._sent_index = self._work.sent_index()
        except OSError:
            # Only the notice is lost: a folder that cannot be read must not keep the review or the send from opening
            logger.warning("Could not list the sent folders of %s", self._work.root, exc_info=True)
            self._sent_index = {}

    def _folder_label(self, detail: str) -> str:
        assert self._work is not None  # shown only with a folder open
        return f" {self._work.root.name}  ·  {detail}"

    # ------------------------------------------------------------------
    # LOADING
    # ------------------------------------------------------------------

    def _read_folder(self, saved: dict[str, Photo]) -> None:
        """Reads the folder again: saved photos that did not change are kept, the rest is read (R2, R3)."""
        assert self._work is not None  # called by _show_folder, which sets it
        files = self._work.inputs()
        self._load_snapshot = snapshot(files)
        self._read_sent_index()
        self._load(files, saved, replace=True)

    def _on_focus_out(self, _event=None) -> None:
        # Within the window the focus lands on another widget right after: only then is it known whether the
        # window itself lost it.
        if not self._destroyed and self._away_job is None:
            self._away_job = self.after_idle(self._check_away)

    def _check_away(self) -> None:
        self._away_job = None
        if self._destroyed:
            return
        # A native dialog of the app (the file picker) also counts as away: closing it only compares the folder
        # listing, and reads only what changed.
        try:
            away = self._top.focus_get() is None
        except KeyError:  # a widget Tcl made that tkinter does not know: still inside the window
            away = False
        self._away = self._away or away

    def _on_focus_in(self, _event=None) -> None:
        # While a load runs the folder is not checked: the mark stays, so photos dropped meanwhile are found on
        # the next focus after a Cancelar too.
        if self._away and not self._loading:
            self._away = False
            self._reload_if_changed()

    def _reload_if_changed(self) -> None:
        # Not during a send: the worker moves the photos out, and the review follows its results instead. Nor
        # under the summary: its "Enviar" sends what it shows; closing it checks the folder again
        if self._work is None or self._loading or self._run is not None or self._summary is not None:
            return
        if not self._work.inputs_dir.is_dir():
            # Gone for a moment (deleted, drive away): reloading would empty the review and save it empty.
            return
        files = self._work.inputs()
        if snapshot(files) != self._snapshot:
            # Copies: reconcile updates them on the worker thread, never the photos on screen. Which were
            # confirmed now tells a confirmation reconcile took away from one given during the read.
            photos = self._batch.visible()
            self._confirmed_before = {photo.name for photo in photos if photo.confirmed}
            self._read_folder({photo.name: dataclasses.replace(photo) for photo in photos})

    def _add_photos(self) -> None:
        if self._loading or self._work is None:
            return
        picked = filedialog.askopenfilenames(parent=self, title="Adicionar fotos", filetypes=_PHOTO_TYPES)
        if not picked:
            return
        try:
            copied = self._work.copy_in(Path(name) for name in picked)
        except OSError:
            # The photos copied before the failure are read when the window gets the focus back.
            logger.warning("Could not copy the photos into %s", self._work.inputs_dir, exc_info=True)
            self.banner.show(Tone.WARNING, _COPY_FAILED)
            return
        if copied:
            self._added = copied
            self._load(copied, {}, replace=False)

    def _load(self, files: Sequence[Path], saved: dict[str, Photo], replace: bool) -> None:
        self._loading = True
        self._replace = replace
        self._listed = [path.name for path in files]
        self._stop = threading.Event()
        self.btn_folder.configure(text=self._folder_label("lendo…"), state="disabled")
        self._add_style = show_cancel(self.btn_add, self._cancel)
        worker = LoadWorker(
            files=files, saved=saved, stop_event=self._stop, after_fn=self.after,
            on_known=self._on_known, on_photo=self._on_photo,
            on_done=lambda ocr_unavailable: self._on_loaded(ocr_unavailable, finished=True),
            on_cancel=lambda ocr_unavailable: self._on_loaded(ocr_unavailable, finished=False),
        )
        threading.Thread(target=worker.run, daemon=True).start()
        self._cancelled = False
        if self.banner.visible and self.banner.text == _CANCELLED:
            self.banner.hide()
        # Right away: after a folder switch the list must not keep the previous folder's photos while hashing.
        self._render()

    def _cancel(self) -> None:
        if self._stop is not None:
            self._stop.set()

    def _on_known(self, photos: list[Photo]) -> None:
        if self._destroyed:
            return
        if self._replace:
            # Photos no longer in the folder are dropped (R3); what was typed during the read is kept (#47).
            # With the discarded photos: one discarded during the read stays discarded (#68)
            self._batch = Batch(reloaded(self._batch.all_photos(), photos, self._listed, self._confirmed_before))
            self._pending = set(self._listed) - {photo.name for photo in photos}
            self._schedule_save()
        self._check_portal(self._batch.visible())
        self._render()

    def _on_photo(self, photo: Photo, done: int, total: int) -> None:
        if self._destroyed:
            return
        self._pending.discard(photo.name)
        if self._batch.ignores_read(photo):
            # Discarded while it was read (#68): the screen decides, a read in the background does not undo it.
            # Another file under that name is a new photo and comes in (#75).
            return
        self._batch.add(photo)
        self._check_portal([photo])
        if self._images is not None:
            self._images.forget(photo.name)  # read just now: new or changed content, older images are stale
            if photo.name == self._current:
                self._refresh_open_photo()
            elif self._compare is not None and self._compare.shows(photo.name):
                self._prepare_compare()  # its images were just forgotten: the dialog asks for the new ones
        self.btn_folder.configure(text=self._folder_label(f"lendo {done} de {total}"))
        self._schedule_save()
        if self._render_job is None:  # at most every 250 ms while photos arrive
            self._render_job = self.after(_RENDER_INTERVAL_MS, self._render)

    def _on_loaded(self, ocr_unavailable: bool, finished: bool) -> None:
        if self._destroyed:
            return
        self._loading = False
        self.btn_folder.configure(state="normal")
        restore_button(self.btn_add, self._add_style)
        # Also after Cancelar: the folder counts as seen, so a focus does not start again the read the user
        # just stopped. The photos left unread are read when the Upload is opened again or the folder changes.
        if self._replace:
            self._snapshot = self._load_snapshot
        else:
            self._snapshot.update(snapshot(self._added))
        self._cancelled = not finished
        if self._pending:
            # Cancelled while changed photos were read again: their old number, date and confirmation belong to
            # another image, so they leave the list until the Upload is opened again (#67).
            self._batch.drop(self._pending)
            self._pending = set()
            self._schedule_save()
        if self._cancelled:
            self.banner.show(Tone.INFO, _CANCELLED)
        if ocr_unavailable:
            self.banner.show(Tone.WARNING, _OCR_MISSING)
        self._render()
        if finished:
            # Photos dropped in the folder during the load: the focus came back while it ran and was ignored.
            # This checks the folder, so a focus mark left from then must not reload it again mid-typing.
            self._away = False
            self._reload_if_changed()

    def _render(self) -> None:
        if self._render_job is not None:
            self.after_cancel(self._render_job)
            self._render_job = None
        counts = self._batch.counts()
        if self._chip is not Chip.ALL and not counts[self._chip]:
            self._on_chip(Chip.ALL.name)  # e.g. the last photo of "Sem data" got a date
            return
        self.chips.set_counts({chip.name: count for chip, count in counts.items()})
        self._checked &= {photo.name for photo in self._batch.visible()}  # photos gone from the folder
        # On a first open nothing is known yet: the list waits for the first photo instead of calling it empty.
        empty = _READING if self._loading else _CANCELLED_LIST if self._cancelled else _EMPTY_LIST
        rows = self._batch.rows(self._chip)
        self.list.show(rows, empty, self._checked, self._current)
        self._update_batch_bar()
        # Not during a read: the ready photos could still change under the summary
        # Not with the session lost by a send: it would fail at once and mark every ready photo as a failure
        self.bottom.update_summary(
            self._batch.summary(), can_send=not self._loading and self._work is not None and not self._session_lost,
        )
        if not self._loading and self._work is not None:
            count = len(self._batch.visible())  # discarded photos left the folder
            self.btn_folder.configure(text=self._folder_label(f"{count} foto" if count == 1 else f"{count} fotos"))
        if self._current not in {photo.name for photo in self._batch.visible()}:
            self._current = None  # left the folder
        if self._current is None and rows:
            self._open_photo(rows[0][0].name)
        elif self._current is None:
            self.panel.clear()
        else:
            self._show_header()

    # ------------------------------------------------------------------
    # PHOTO PANEL
    # ------------------------------------------------------------------

    def _open_photo(self, name: str) -> None:
        """Opens a photo in the panel; its images come from memory at once or from the image worker (R9, R10)."""
        if self._images is None or self._work is None:
            return
        # A click on the list takes no focus, so what is typed is applied first: to the photo left behind, or to
        # the same photo when its row is clicked again.
        applied = self._current is None or self.panel.fields.commit_pending()
        if not applied and name != self._current:
            return  # a refused value keeps the photo open with its message, instead of being lost unseen
        another = name != self._current
        if another:
            self._hide_result()
            if self.panel.fields.focused_field() is not None:
                self.focus_set()  # out of the fields, so 1–9 and Enter work at once on this photo (R16)
        self._current = name
        self.list.set_current(name)
        self._show_header()
        # Another photo: both fields show it. The same one again: a refused value of it stays in its field.
        self._show_fields(values=applied or another, force=("nfe", "date") if another else ())
        self._load_images(name)
        self._check_first(name)

    def _refresh_open_photo(self) -> None:
        """The open photo was read again in the background (its file changed). Nothing typed is applied, since
        the user did not choose to leave it and may be halfway through a number: what they typed stays in the
        field, and a field they did not touch shows the new reading."""
        assert self._current is not None  # called only for the open photo
        self._show_header()
        self._show_fields(values=True)  # each field with nothing typed shows the new reading; the others keep it
        self._load_images(self._current)

    def _load_images(self, name: str) -> None:
        assert self._images is not None  # a photo opens only with a folder, which starts the worker
        shown = [photo.name for photo, _ in self._batch.rows(self._chip)]
        kept = self._images.cached(name)
        if kept is None:
            self.panel.show_loading()
        self._images.focus(self._item(name), [self._item(other) for other in neighbors(shown, name)])
        self._prepare_compare()  # focus() cleared the queue, with the dialog's photos

    def _item(self, name: str) -> tuple[str, Path, tuple[int, int] | None]:
        assert self._work is not None  # images are asked only with a folder open
        return name, self._work.inputs_dir / name, self._batch.photo(name).date_box

    def _fit_list(self, width: int) -> None:
        """The list at the design's width, or narrower when the panel beside it would have no room for its
        fields. `width` in physical px; the widths are logical."""
        free = width / ctk.ScalingTracker.get_widget_scaling(self) - _LIST_WIDTH - theme.SPACE_LG
        wanted = _LIST_WIDTH if free >= _PANEL_MIN_WIDTH else _NARROW_LIST_WIDTH
        if self.card.cget("width") != wanted:
            self.card.configure(width=wanted)

    def _show_header(self) -> None:
        assert self._current is not None  # drawn only with a photo open
        photo = self._batch.photo(self._current)
        # As the Nº of the list: the place in the filtered rows, blank when the photo left the filter
        shown = [p.name for p, _ in self._batch.rows(self._chip)]
        at = shown.index(photo.name) if photo.name in shown else None
        self.panel.show_photo(
            panel_title(photo), self._batch.status(photo.name), photo.name, position_label(at, len(shown)),
        )
        # A duplicate is resolved first (R19); then the portal's red notice, then an invoice already filed (R2)
        other = self._batch.duplicate_of(photo.name)
        # A duplicate always has the number it shares with the other photo
        duplicate = duplicate_notice(photo.nfe, other) if other is not None and photo.nfe is not None else None
        self.panel.show_duplicate(duplicate)
        self.panel.show_notice(None if duplicate else panel_notice(
            sent_notice(photo.nfe, self._sent_index, date.today()),
            system_notice(photo, checking=self._portal is not None),
        ))
        self._show_fields(values=False)

    # ------------------------------------------------------------------
    # FIELDS
    # ------------------------------------------------------------------

    def _show_fields(self, values: bool, force: tuple[Field, ...] = ()) -> None:
        """The fields of the open photo. `values` rewrites the entries that hold nothing typed (and the field just
        applied); `force` rewrites those fields whatever they hold."""
        assert self._current is not None  # drawn only with a photo open
        photo = self._batch.photo(self._current)
        status = self._batch.status(photo.name)
        self.panel.fields.show(fields_of(photo, status, self._batch.batch_dates()), values, force)

    def _editing(self) -> Photo | None:
        """The open photo while the fields can change it: not after leaving the screen, when a FocusOut can
        still arrive during the teardown."""
        if self._destroyed or self._current is None:
            return None
        try:
            return self._batch.photo(self._current)
        except KeyError:
            return None

    def _commit_nfe(self, text: str) -> bool:
        """A new number is a new invoice: the photo goes back to "A conferir" (R11). False when refused."""
        photo = self._editing()
        if photo is None:
            return True
        try:
            nfe = parse_nfe(text)
        except NfeError as error:
            self.panel.fields.show_error("nfe", str(error))
            return False
        if nfe is None:
            # An emptied field does not clear the number: that would also drop the portal's date lock (R14). A
            # wrong number is cleared through "O número desta está errado" (R19).
            self.panel.fields.restore("nfe")
            return True
        if nfe == photo.nfe:
            # Nothing changed ("004396825" is the same number): the field shows the stored value again, or that
            # text would stay "typed" and be applied over a later reading of the photo.
            self.panel.fields.restore("nfe")
            return True
        photo.set_nfe(nfe)  # a new number drops the old answer: the portal is asked again, first (R11)
        self._check_first(photo.name)
        self._field_applied()
        return True

    def _commit_date(self, text: str) -> bool:
        photo = self._editing()
        if photo is None or photo.date_locked:
            return True
        if photo.typed_date is not None and text.strip() == full(photo.typed_date):
            # Unchanged: not checked again, or a date saved months ago would now be "muito antiga".
            self.panel.fields.restore("date")
            return True
        try:
            value = parse_date(text, date.today())
        except DateError as error:
            self.panel.fields.show_error("date", str(error))
            return False
        # "14/11" for 14/11/2026 is shown as stored again, as for the number. An emptied field does not clear
        # the date either (a "Pronta" photo would drop to "Sem data" from one slip): another date replaces it.
        if value is None or value == photo.typed_date:
            self.panel.fields.restore("date")
            return True
        photo.set_typed_date(value)
        self._field_applied()
        return True

    def _pick_date(self, value: date) -> None:
        """A date already used in the review (R13); a system date is never changed (R14)."""
        # The button takes no focus: a number typed but not applied would be overwritten by the redraw. A date
        # being typed is not applied: the picked one replaces it.
        if not self.panel.fields.commit_pending(only=("nfe",)):
            return
        photo = self._editing()
        if photo is None or photo.date_locked:
            return
        photo.set_typed_date(value)
        self._field_applied(force=("date",))  # the picked date replaces what was being typed

    def _field_applied(self, force: tuple[Field, ...] = ()) -> None:
        self._schedule_save()
        self._render()
        self._show_fields(values=True, force=force)

    def _on_images(self, name: str, prepared: Prepared) -> None:
        if self._destroyed or self._work is None:
            return
        if name in {photo.name for photo in self._batch.visible()}:
            photo = self._batch.photo(name)
            if prepared.date_box is not None and photo.date_box != prepared.date_box:
                photo.date_box = prepared.date_box  # the slow label search does not run again on reopening (R3)
                self._schedule_save()
        if name == self._current:
            self.panel.show_images(prepared)
        if self._compare is not None and self._compare.shows(name):
            self._compare.show_images(name, prepared)

    def _step(self, offset: int) -> None:
        """↑/↓ of the panel: the previous or next photo of the list as it is filtered."""
        shown = [photo.name for photo, _ in self._batch.rows(self._chip)]
        everything = [photo.name for photo in self._batch.visible()]
        target = step_from(shown, everything, self._current, offset)
        if target is not None:
            self._open_photo(target)

    # ------------------------------------------------------------------
    # FILTERS AND BATCH ACTIONS
    # ------------------------------------------------------------------

    def _on_chip(self, key: str) -> None:
        self._chip = Chip[key]
        self.chips.set_active(key)
        self._render()

    def _toggle(self, name: str) -> None:
        self._hide_result()
        self._checked ^= {name}
        self._render()

    def _toggle_all(self) -> None:
        """The heading box: checks every row of the filter, or clears them when all are checked."""
        self._hide_result()
        shown = {photo.name for photo, _ in self._batch.rows(self._chip)}
        if shown <= self._checked:
            self._checked -= shown
        else:
            self._checked |= shown
        self._render()

    def _clear_checked(self) -> None:
        self._hide_result()
        self._checked.clear()
        self._render()

    def _update_batch_bar(self) -> None:
        if not self._checked:
            self.batch_bar.pack_forget()
            return
        hidden = len(self._checked - set(self._shown()))  # the actions apply to them too (#51)
        self.batch_bar.update_selection(len(self._checked), self._batch.batch_dates(), hidden)
        if not self.batch_bar.winfo_manager():
            self.batch_bar.pack(fill="x", padx=theme.SPACE_MD, pady=(theme.SPACE_MD, 0), before=self.list)

    def _apply_date(self, value) -> None:
        """Skips the photos with a system date (R8): the portal's date always wins."""
        # The bar takes no focus: a number typed in the open photo is applied first, or the redraw drops it. Only
        # when the open photo is among the checked ones (otherwise its fields are not redrawn), and not a date
        # being typed: the batch date replaces it, as with the date buttons of the panel.
        open_checked = self._current in self._checked
        if open_checked and not self.panel.fields.commit_pending(only=("nfe",)):
            return
        result = self._batch.apply_date(self._checked, value)
        # The selection stays: "Marcar conferidas" on the same photos is the usual next step
        self._batch_done(result.changed, (), result.locked > 0, date_result_message(result, value))
        if open_checked:
            self._show_fields(values=True, force=("date",))  # the batch date replaces what was being typed

    def _confirm_checked(self) -> None:
        """Only the photos with an invoice number and a date are confirmed (R8)."""
        # As for the batch dates: what is typed in the open photo counts before deciding what can be confirmed.
        if self._current in self._checked and not self.panel.fields.commit_pending():
            return
        result = self._batch.confirm_many(self._checked)
        skipped = result.incomplete + result.duplicates > 0
        # The confirmed photos are done: they leave the selection, and those left out stay checked to fix them
        self._batch_done(result.confirmed, result.changed_names, skipped, confirm_result_message(result))

    def _batch_done(self, changed: int, done: tuple[str, ...], skipped: bool, message: str) -> None:
        """Says what a batch action did and what it left out (#51); the `done` photos leave the selection (#78).

        A notice that still holds (the session expired, the progress could not be saved, no OCR) is not covered:
        the message is not shown then. Otherwise it goes away at the next action (_hide_result)."""
        if changed:
            self._schedule_save()
            self._checked.difference_update(done)
        if not (self.banner.visible and self.banner.text in (_SESSION_LOST, _SAVE_FAILED, _OCR_MISSING)):
            # Left-out photos are the part to act on: a warning even when others changed
            tone = Tone.WARNING if skipped else Tone.OK if changed else Tone.INFO
            self.banner.show(tone, message)
            self._result_notice = message
        self._render()

    def _hide_result(self) -> None:
        """The result of the last batch action describes a state that the next action changes."""
        if self._result_notice is not None and self.banner.visible and self.banner.text == self._result_notice:
            self.banner.hide()
        self._result_notice = None

    # ------------------------------------------------------------------
    # CONFIRM AND DISCARD
    # ------------------------------------------------------------------

    def _shown(self) -> list[str]:
        return [photo.name for photo, _ in self._batch.rows(self._chip)]

    def _confirm_current(self) -> None:
        """"Confirmar e próxima" (R17): what is typed is applied first; a photo missing its number or date is not
        confirmed and the cursor goes to that field; a duplicate is compared first. Then the next pending one."""
        name = self._current
        if name is None or not self.panel.fields.commit_pending():
            return
        try:
            self._batch.confirm(name)
        except MissingField as missing:
            self.panel.fields.focus_field(missing.field)
            return
        except DuplicateUnresolved:
            self._open_compare()  # what has to be done before confirming it
            return
        self._schedule_save()
        self._render()
        following = self._batch.next_pending(name, self._shown())
        if following is not None and following != self._current:
            self._open_photo(following)

    def _discard_current(self) -> None:
        """"Descartar foto" (R18): the file goes to descartadas/ (never overwriting), and what is typed in the
        fields goes with the photo, unapplied. Then the next pending one, or the next in the list."""
        name = self._current
        if name is None or self._work is None or not self._move_to_discarded(name):
            return
        self._batch.discard(name)
        self._schedule_save()
        shown = self._shown()
        following = self._batch.next_pending(name, shown) or step_from(shown, self._names(), name, 1) or (
            step_from(shown, self._names(), name, -1))
        self._current = None  # the photo is gone: nothing typed in its fields is applied
        if following is not None:
            self._open_photo(following)
        self._render()

    def _move_to_discarded(self, name: str) -> bool:
        """Moves the file to descartadas/ (R18). False, with the notice, when it stayed in the folder."""
        assert self._work is not None  # the callers check it
        try:
            self._work.discard(name)
        except FileNotFoundError:
            if not self._work.inputs_dir.is_dir():
                # The folder itself is gone for a moment (a network drive, a pen drive): the file was not moved
                self.banner.show(Tone.WARNING, _DISCARD_FAILED)
                return False
            # Only the file is gone from the folder: it leaves the list all the same
        except OSError:
            logger.warning("Could not move %s to the discarded folder", name, exc_info=True)
            self.banner.show(Tone.WARNING, _DISCARD_FAILED)
            return False
        self._checked.discard(name)
        # This change of the folder is ours: no reload for it, also when a running load ends with its own listing
        self._snapshot.pop(name, None)
        self._load_snapshot.pop(name, None)
        return True

    def _names(self) -> list[str]:
        return [photo.name for photo in self._batch.all_photos()]

    # ------------------------------------------------------------------
    # COMPARE (R19)
    # ------------------------------------------------------------------

    def _open_compare(self) -> None:
        """"Comparar as duas": the open photo and the first other one with its number. What is typed is applied
        first, since the window shows the photos as they are and a new number may end the duplicate."""
        name = self._current
        if name is None or self._compare is not None or self._images is None:
            return
        if not self.panel.fields.commit_pending():
            return
        other = self._batch.duplicate_of(name)
        photo = self._batch.photo(name)
        if other is None or photo.nfe is None:  # a duplicate always has the number it shares
            return
        photos = [("Esta foto", photo, self._batch.status(name)),
                  ("Outra foto", self._batch.photo(other), self._batch.status(other))]
        self._compare = CompareDialog(
            self, photo.nfe, photos, on_keep=self._keep, on_wrong=self._wrong_number, on_close=self._close_compare,
        )
        self._prepare_compare()

    def _prepare_compare(self) -> None:
        """Asks for the dialog's photos. Again whenever the image queue was cleared (another photo opened in the
        panel) or a photo of it was read again during a load, or its card would wait forever."""
        if self._compare is None or self._images is None:
            return
        for name in self._compare.names:
            if self._visible(name):
                self._images.prepare(*self._item(name))

    def _close_compare(self, back: bool = True) -> None:
        """`back`: the review goes on behind it (not when the screen itself is leaving, nor before a choice is
        applied: the choice comes first, then _back_from_compare)."""
        if self._compare is None:
            return
        dialog, self._compare = self._compare, None
        dialog.destroy()
        # The release of an Enter that opened the dialog went to it: one press here must confirm again
        self._enter_held = False
        if back:
            self._back_from_compare()

    def _back_from_compare(self) -> None:
        # The dialog had the focus and is borderless: Windows does not give it back to the app window by itself
        self.focus_force()
        # Leaving the app while the dialog was open did not mark the window as away: photos dropped in the folder
        # meanwhile would wait for the next focus change. After the choice, so a reload copies the photos with it.
        self._reload_if_changed()

    def _visible(self, name: str) -> bool:
        return name in {photo.name for photo in self._batch.visible()}

    def _keep(self, kept: str, dropped: str) -> None:
        self._close_compare(back=False)
        self._apply_keep(kept, dropped)
        self._back_from_compare()

    def _apply_keep(self, kept: str, dropped: str) -> None:
        """"Ficar com esta": the other file goes to descartadas/ and its date and portal answer move over when
        this one has none. The kept photo stays "A conferir", open in the panel."""
        # A reload while the window was open may have changed either photo: then nothing is decided
        if not (self._visible(kept) and self._visible(dropped)) or self._batch.duplicate_of(kept) is None or (
                self._batch.photo(kept).nfe != self._batch.photo(dropped).nfe):
            self._render()
            return
        if not self._move_to_discarded(dropped):
            return
        self._batch.keep(kept, dropped)
        self._schedule_save()
        if self._current == dropped:
            self._current = None  # discarded: nothing typed in its fields is applied
        self._open_photo(kept)
        self._render()

    def _wrong_number(self, name: str) -> None:
        """"O número desta está errado": only this photo loses its number ("Não lida"), and the cursor goes to it."""
        self._close_compare(back=False)
        if not self._visible(name):
            self._render()
            self._back_from_compare()
            return
        self._batch.wrong_number(name)
        self._schedule_save()
        if name != self._current:
            self._open_photo(name)
        self._render()
        self._show_fields(values=True, force=("nfe",))
        self._back_from_compare()
        self.panel.fields.focus_field("nfe")

    # ------------------------------------------------------------------
    # SEND (Etapa 7)
    # ------------------------------------------------------------------

    def _open_summary(self) -> None:
        """"Enviar N canhotos": what is typed is applied first, then the summary by delivery date (R1)."""
        if (self._loading or self._work is None or self._compare is not None or self._summary is not None
                or self._session_lost):
            return
        if self._current is not None and not self.panel.fields.commit_pending():
            return
        found, pending = groups(self._batch)
        if not found:
            self._render()  # the value just applied left nothing ready: the button follows
            return
        self._summary_groups = found
        # Read again: enviados/ may have changed in the Explorer meanwhile. The panel takes the new index too;
        # the summary counts only the ready photos among those it flags, since only they go
        self._read_sent_index()
        if self._current is not None:
            self._show_header()  # the open photo's "Já enviada" follows the index the summary counts with
        self._summary = SendSummary(
            self, found, pending, already_sent(self._batch, self._sent_index),
            on_send=self._send_from_summary, on_close=self._close_summary,
        )

    def _close_summary(self, back: bool = True) -> None:
        if self._summary is None:
            return
        dialog, self._summary = self._summary, None
        dialog.destroy()
        self._enter_held = False
        if back:
            self._back_from_compare()

    def _send_from_summary(self) -> None:
        """"Enviar": the review gives way to step 3 and the worker starts with the groups the summary showed."""
        self._close_summary(back=False)
        found, _ = groups(self._batch)
        # The checks go on while the summary is open: one of them may have lost the session meanwhile
        if self._loading or self._work is None or not found or self._session_lost:
            self._back_from_compare()
            return
        if found != self._summary_groups:
            # A portal answer changed a date while the summary was open: an upload cannot be undone, so the
            # user confirms the new split first
            self._open_summary()
            if self._summary is None:
                self._back_from_compare()  # no new summary took the focus: the review gets it back
            return
        # The borderless dialog had the focus: Windows does not give it back to the app window by itself
        self.focus_force()
        self._save()
        # The checks stop so the send does not share the portal with them. A request already under way still
        # ends on its own thread: two logins at once when the token expires right then is #91
        if self._portal is not None:
            self._portal.stop()
            self._portal = None
        items = send_items(self._batch, found)
        self._run = SendRun(found, items, self._work.root)
        self.banner.hide()
        self.content.pack_forget()
        self.bottom.pack_forget()
        # Nothing may change the folder while photos are moved out of it
        self.btn_add.pack_forget()
        self.btn_folder.pack_forget()
        self.steps.set_active(3)
        self.send_view.start(self._run)
        self.send_view.pack(fill="both", expand=True, pady=(0, 14))
        self._start_sender(items)

    def _start_sender(self, items) -> None:
        assert self._work is not None  # a send starts only with a folder open
        self._phase = Phase.RUNNING
        self._sender = SendWorker(
            self._session, self._work, items, relogin=self._relogin, after_fn=self.after,
            on_result=self._on_send_result, on_done=self._on_send_done, on_session_lost=self._on_send_session_lost,
            on_paused=self._on_send_paused,
        )
        self._sender.start()
        self._refresh_send()

    def _refresh_send(self) -> None:
        visible = self._batch.visible()
        # The disk is checked only when the footer with "Abrir pasta enviados" shows, not after every result
        done = self._phase in (Phase.DONE, Phase.STOPPED)
        has_sent_folder = done and self._work is not None and self._work.sent_dir.is_dir()
        self.send_view.refresh(
            self._phase, remaining=len(visible), has_sent_folder=has_sent_folder,
            pending=self._batch.summary().pending,
        )

    def _on_send_result(self, result: Result) -> None:
        """Each answer reaches the review at once (R6): a photo that left the folder leaves the list, one that
        stayed keeps the result to show, and the progress is saved."""
        if self._destroyed or self._run is None:
            return
        self._run.record(result)
        self._apply_result(result)
        self._refresh_send()

    def _apply_result(self, result: Result) -> None:
        name = result.item.name
        if name not in {photo.name for photo in self._batch.visible()}:
            return
        if result.outcome.moves and result.filed is not None:
            self._batch.drop([name])
            # This change of the folder is ours, as with "Descartar foto": no reload for it on the way back
            self._snapshot.pop(name, None)
            self._load_snapshot.pop(name, None)
            if self._images is not None:
                self._images.forget(name)
        else:
            self._batch.photo(name).last_send = LastSend(result.outcome.label, result.detail, datetime.now())
        self._schedule_save()
        # The review is hidden during the send: drawn once on the way back, not after every result

    def _end_send(self) -> None:
        """What was left in the queue never reached the portal: it shows as a failure to try again."""
        assert self._run is not None  # a send in progress has its run
        self._sender = None
        left = self._run.interrupt()
        self._phase = Phase.STOPPED if left else Phase.DONE
        for result in left:
            self._apply_result(result)
        self._save()
        self._read_sent_index()  # what this send filed shows as "Já enviada" back in the review

    def _on_send_paused(self) -> None:
        if self._destroyed or self._sender is None:
            return
        self._phase = Phase.PAUSED
        self._refresh_send()

    def _on_send_done(self) -> None:
        if self._destroyed or self._run is None:
            return
        self._end_send()
        self._refresh_send()
        self._leave_if_stopped()

    def _on_send_session_lost(self) -> None:
        """What was not sent stays in the folder; the user logs in again, as on the other screens."""
        if self._destroyed or self._run is None:
            return
        self._session_lost = True
        self._run.lose_session()
        self._end_send()
        self._phase = Phase.STOPPED
        self.banner.show(Tone.ERROR, _SESSION_LOST)
        self._refresh_send()
        self._leave_if_stopped()

    def _pause_send(self) -> None:
        if self._sender is None or self._phase is not Phase.RUNNING:
            return
        self._sender.pause()
        self._phase = Phase.PAUSING
        self._refresh_send()

    def _resume_send(self) -> None:
        if self._sender is None or self._phase is not Phase.PAUSED:
            return
        self._phase = Phase.RUNNING
        self._sender.resume()
        self._refresh_send()

    def _retry_send(self) -> None:
        """"Tentar de novo": only the failures, each starting with a new lookup (D4)."""
        if self._run is None or self._sender is not None or self._session_lost:
            return
        items = self._run.retry()
        if not items:
            return
        self.send_view.follow()
        self._start_sender(items)

    def _leave(self, action: Callable[[], None]) -> None:
        """Voltar, Sair or closing the window: during a send, even paused, it asks first (D5)."""
        if self._sender is None or self._exit is not None:
            # During "Parando…" only the window's X gets here: it leaves at once, so a slow portal never holds the app
            action()
        elif self._stop_dialog is None:
            self._stop_dialog = StopSend(
                # "Pausando…" ends paused too: "Continuar enviando" would promise the opposite
                self, paused=self._phase in (Phase.PAUSED, Phase.PAUSING), on_stop=lambda: self._stop_and_leave(action),
                on_close=self._close_stop,
            )

    def _close_stop(self, focus: bool = True) -> None:
        if self._stop_dialog is not None:
            dialog, self._stop_dialog = self._stop_dialog, None
            dialog.destroy()
            if focus:
                self.focus_force()  # the borderless dialog had it: Windows does not give it back by itself

    def _stop_and_leave(self, action: Callable[[], None]) -> None:
        """Paused, or already over, it leaves at once; otherwise once the invoice under way ends, so its photo is
        moved before the screen goes."""
        if self._sender is None:
            action()
            return
        if self._phase is Phase.PAUSED:
            self._sender.stop()
            self._end_send()  # what was left in the queue is marked and saved, as when a running send stops
            action()
            return
        self._exit = action
        if self._stop_dialog is not None:  # always open here: this is its "Parar e sair"
            self._stop_dialog.stopping()
        self._sender.stop()

    def _leave_if_stopped(self) -> None:
        if self._exit is not None:
            self._exit()
        else:
            # The send ended on its own: "Parar o envio e sair?" no longer holds. The focus goes back only with the
            # app in front, never pulled away from another program
            self._close_stop(focus=self._in_front())

    def _in_front(self) -> bool:
        try:
            return self._top.focus_get() is not None
        except KeyError:  # a widget Tcl made that tkinter does not know: still inside the window
            return True

    def _open_sent_folder(self) -> None:
        if self._work is not None and self._work.sent_dir.is_dir():
            os.startfile(self._work.sent_dir)

    def _leave_send(self) -> None:
        self._run = None
        self.send_view.pack_forget()
        self.banner.hide()
        if self._dirty:
            self.banner.show(Tone.WARNING, _SAVE_FAILED)  # still not saved: the user must not think it was

    def _back_to_review(self) -> None:
        """"Voltar às N pendentes": the review of what stayed, as it was left."""
        if self._sender is not None:
            return
        self._leave_send()
        self.steps.set_active(2)
        self.btn_add.pack(side="right")
        self.btn_folder.pack(side="right", padx=(0, theme.SPACE_SM))
        self.bottom.pack(side="bottom", fill="x")
        self.content.pack(fill="both", expand=True, pady=(0, 14))
        # The checks first: the open photo's line tells it is being checked
        self._start_portal()
        self._check_portal(self._batch.visible())
        self._on_chip(Chip.ALL.name)
        self._render()
        if self._current is not None:
            self._show_fields(values=True)  # a portal date that came during the send locks its field now
        if self._session_lost:
            self.banner.show(Tone.ERROR, _SESSION_LOST)
        self._reload_if_changed()

    def _new_batch(self) -> None:
        """"Novo lote": the folder is read again, with whatever was dropped in it meanwhile."""
        if self._sender is not None or self._work is None:
            return
        self._save()
        if self._dirty:
            # Reading the folder again now would lose what could not be saved, as when switching folders
            self.banner.show(Tone.WARNING, _SWITCH_BLOCKED)
            return
        self._leave_send()
        self.bottom.pack(side="bottom", fill="x")
        self._show_folder(self._work)
        if self._session_lost:
            self.banner.show(Tone.ERROR, _SESSION_LOST)  # the checks stay off until a new login

    # ------------------------------------------------------------------
    # KEYBOARD (R16)
    # ------------------------------------------------------------------

    def _on_key(self, event) -> str | None:
        """↑/↓, 1–9 and Enter out of the fields; in a field only Enter (apply and confirm) and Esc (undo)."""
        if (self._destroyed or self._current is None or self._compare is not None or self._summary is not None
                or self._run is not None):
            return None  # with a dialog open or the send on screen, the review waits
        field = self.panel.fields.focused_field()
        modified = bool(event.state & (_CONTROL | _ALT))
        action = key_action(event.keysym, in_field=field is not None, modified=modified)
        if isinstance(action, Confirm) and self._enter_held:
            # The key repeats while held down: one press confirms one photo, never the ones after it unseen
            return "break"
        if isinstance(action, Step):
            self._step(action.offset)
        elif isinstance(action, PickDate):
            dates = self._batch.batch_dates()[:9]
            if action.number <= len(dates):
                self._pick_date(dates[action.number - 1])
        elif isinstance(action, Confirm):
            self._enter_held = True
            self._confirm_current()
        elif isinstance(action, Undo) and field is not None:  # Esc undoes only in a field
            self.panel.fields.restore(field)
            self.focus_set()  # out of the field: the shortcuts work again without the mouse
        return "break" if action is not None else None

    def _on_key_release(self, event) -> None:
        if event.keysym in ("Return", "KP_Enter"):
            self._enter_held = False

    def _check_portal(self, photos) -> None:
        """Queues the invoices still without an answer, or whose portal was unavailable."""
        if self._portal is not None:
            self._portal.enqueue(to_check(photos))

    def _check_first(self, name: str) -> None:
        """The photo on screen goes first, also to ask again an "indisponível" (R14)."""
        photo = self._batch.photo(name)
        if self._portal is not None and photo.nfe is not None and to_check([photo], retry=True):
            self._portal.prioritize(photo.nfe)

    def _on_answer(self, nfe: int, info) -> None:
        """Every photo that still has the invoice takes the answer; a system date locks the field (R14). Saved,
        to show when the app is reopened, never to send (R15)."""
        if self._destroyed:
            return
        changed = apply_answer(self._batch.all_photos(), nfe, info)
        if not changed:
            return
        self._schedule_save()
        if self._run is not None:
            return  # a check already under way when the send started: the hidden review is drawn on the way back
        # The list at most every 250 ms, as while photos load: answers come every 0.3 s and the whole list is
        # redrawn each time. The open photo is updated at once.
        if self._render_job is None:
            self._render_job = self.after(_RENDER_INTERVAL_MS, self._render)
        if self._current in changed:
            self._show_header()
            self._show_fields(values=True)  # a portal date locks the field and replaces what was typed in it

    def _on_session_lost(self) -> None:
        """The checks stop (the worker already did); the dates can still be typed."""
        if self._destroyed:
            return
        self._portal = None
        self._session_lost = True  # a send on the same session would fail at once too
        self.banner.show(Tone.ERROR, _SESSION_LOST)
        if self._run is not None:
            # A check already under way when the send started: "Tentar de novo" would fail at once too
            self._run.lose_session()
            self._refresh_send()
            return  # the hidden review is drawn on the way back
        self._render()  # "Enviar" turns off
        if self._current is not None:
            self._show_header()

    # ------------------------------------------------------------------
    # PROGRESS FILE
    # ------------------------------------------------------------------

    def _schedule_save(self) -> None:
        """Several changes in a row are written once, 500 ms after the last one."""
        if self._destroyed:
            return
        self._dirty = True
        if self._save_job is not None:
            self.after_cancel(self._save_job)
        self._save_job = self.after(_SAVE_DELAY_MS, self._save)

    def _save(self) -> None:
        # Always on the UI thread: the temporary file has a fixed name, two saves at once would clash (#43).
        if self._save_job is not None:
            self.after_cancel(self._save_job)
            self._save_job = None
        if self._work is None or not self._dirty:
            return
        try:
            progress.save(self._work.inputs_dir, self._batch.visible())
        except OSError:
            # Held by a sync client or an antivirus (#44): kept dirty, so the next change tries again.
            logger.warning("Could not save the review progress in %s", self._work.inputs_dir, exc_info=True)
            self.banner.show(Tone.WARNING, _SAVE_FAILED)
            return
        self._dirty = False
        if self.banner.visible and self.banner.text == _SAVE_FAILED:
            self.banner.hide()  # saved now: the warning would no longer be true

    def destroy(self) -> None:
        """Voltar, Sair or closing the window: the workers stop and what was reviewed is saved."""
        self._close_compare(back=False)
        self._close_summary(back=False)
        self._close_stop(focus=False)
        self._top.protocol("WM_DELETE_WINDOW", self._top.destroy)
        if self._sender is not None:
            self._sender.stop()  # after the invoice under way; its result no longer reaches the gone screen
        if self._current is not None:
            # A value typed but not applied is saved too; once _destroyed is set, a FocusOut during the teardown
            # does nothing. A refused one is lost: the screen is closing and there is nowhere to show it.
            self.panel.fields.commit_pending()
        self._cancel()
        if self._images is not None:
            self._images.stop()
        if self._portal is not None:
            self._portal.stop()
        if self._render_job is not None:
            self.after_cancel(self._render_job)
            self._render_job = None
        if self._away_job is not None:
            self.after_cancel(self._away_job)
            self._away_job = None
        for sequence, binding in self._focus_bindings.items():
            self._top.unbind(sequence, binding)
        self._save()
        self._destroyed = True
        super().destroy()
