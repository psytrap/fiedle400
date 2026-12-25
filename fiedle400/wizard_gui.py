"""Tkinter graphical wizard for fiedle400 (P127, docs/WIZARD_UI.md).

Standard library only (tkinter.ttk); requires python3-tk on Linux distributions that
split it into a separate package.
"""

import os
import queue
import sys
import threading
import webbrowser
from collections.abc import Callable
from typing import Any

from fiedle400 import __version__, config, console, desaturation, protocol
from fiedle400.wizard import (
    STATUS_NOT_DETECTED,
    DeviceState,
    DownloadOutcome,
    DownloadProgress,
    WizardController,
    format_duration_clock,
    format_session_start,
)

TITLE = "Fiedle400 Downloader"
PROJECT_URL = "github.com/psytrap/fiedle400"
PROJECT_WEB_URL = f"https://{PROJECT_URL}"
LINK_COLOR = "#1a5fb4"
CHECKED = "☑"
UNCHECKED = "☐"
DEFAULT_HOTPLUG_POLL_MS = 1500
QUEUE_POLL_INTERVAL_MS = 40
LINUX_FILE_DIALOG_WIDTH = 860
LINUX_FILE_DIALOG_HEIGHT = 560
LINUX_FILE_DIALOG_SCREEN_MARGIN = 80

SAVE_FILETYPES = [
    ("HTML report", "*.html"),
    ("SpO2 file", "*.spo2"),
    ("CSV", "*.csv"),
    ("JSON", "*.json"),
]
OPEN_SPO2_FILETYPES = [("SpO2 file", "*.spo2 *.SpO2")]
SAVE_HTML_FILETYPES = [("HTML report", "*.html")]
TYPE_TO_EXTENSION = {
    "HTML report": ".html",
    "SpO2 file": ".spo2",
    "CSV": ".csv",
    "JSON": ".json",
}


class GuiUnavailableError(RuntimeError):
    """Raised when tkinter is missing or no graphical display is available."""


def _import_tkinter():
    try:
        import tkinter
        from tkinter import filedialog, messagebox, simpledialog, ttk
    except ImportError as error:
        raise GuiUnavailableError(f"tkinter is not installed ({error})") from error
    return tkinter, filedialog, messagebox, simpledialog, ttk


def _sync_extension_with_type(path: str, selected_type: str) -> str:
    extension = TYPE_TO_EXTENSION.get(selected_type)
    if not extension:
        return path
    stem, current_extension = os.path.splitext(path)
    if current_extension.lower() in TYPE_TO_EXTENSION.values() and current_extension.lower() != extension:
        return f"{stem}{extension}"
    return path


def _ensure_tk_icon(root, tkinter_module, icon_name: str) -> str | None:
    try:
        if icon_name not in root.tk.call("image", "names"):
            tk_library = root.tk.call("set", "::tk_library")
            root.tk.call("source", os.path.join(tk_library, "icons.tcl"))
        if icon_name in root.tk.call("image", "names"):
            return icon_name
    except tkinter_module.TclError:
        return None
    return None


def _configure_styles(root, ttk_module, theme: str | None = None) -> None:
    style = ttk_module.Style(root)
    if theme:
        style.theme_use(theme)
    elif sys.platform.startswith("linux") and "clam" in style.theme_names():
        style.theme_use("clam")
    base_font = "TkDefaultFont"
    style.configure("Heading.TLabel", font=(base_font, 14, "bold"))
    style.configure("Muted.TLabel", foreground="#5b6470")
    style.configure("Accent.TButton", font=(base_font, 10, "bold"))
    style.configure("Treeview", rowheight=24)


def _configure_linux_file_dialog(root, tkinter_module) -> None:
    """Enlarge Tk's narrow built-in Linux file chooser (TkFDialog) on first map."""
    if not sys.platform.startswith("linux"):
        return

    sized_dialogs: set[str] = set()

    def enlarge_on_map(widget_path: str) -> None:
        if widget_path in sized_dialogs:
            return
        try:
            if root.tk.call("winfo", "toplevel", widget_path) != widget_path:
                return
            screen_width = int(root.tk.call("winfo", "screenwidth", widget_path))
            screen_height = int(root.tk.call("winfo", "screenheight", widget_path))
            target_width = min(LINUX_FILE_DIALOG_WIDTH, max(1, screen_width - LINUX_FILE_DIALOG_SCREEN_MARGIN))
            target_height = min(LINUX_FILE_DIALOG_HEIGHT, max(1, screen_height - LINUX_FILE_DIALOG_SCREEN_MARGIN))
            current_width = int(root.tk.call("winfo", "reqwidth", widget_path))
            current_height = int(root.tk.call("winfo", "reqheight", widget_path))
            if current_width < target_width or current_height < target_height:
                root.tk.call(
                    "wm",
                    "geometry",
                    widget_path,
                    f"{max(current_width, target_width)}x{max(current_height, target_height)}",
                )
            sized_dialogs.add(widget_path)
        except tkinter_module.TclError:
            pass

    def forget_on_destroy(widget_path: str) -> None:
        sized_dialogs.discard(widget_path)

    map_callback = root.register(enlarge_on_map)
    destroy_callback = root.register(forget_on_destroy)
    try:
        root.tk.call("bind", "TkFDialog", "<Map>", f"+{map_callback} %W")
        root.tk.call("bind", "TkFDialog", "<Destroy>", f"+{destroy_callback} %W")
    except tkinter_module.TclError:
        pass


class WizardApp:
    """Tkinter window implementing screens 2.1 through 2.8 of docs/WIZARD_UI.md."""

    def __init__(
        self,
        root,
        controller: WizardController,
        initial_state: DeviceState | None = None,
        ask_save_as=None,
        ask_open_spo2=None,
        ask_save_html=None,
        ask_yes_no=None,
        ask_ok_cancel=None,
        ask_string=None,
        show_info=None,
        show_warning=None,
        show_error=None,
        ask_overwrite=None,
        open_url: Callable[[str], Any] | None = None,
        enable_polling: bool = True,
        poll_interval_ms: int = DEFAULT_HOTPLUG_POLL_MS,
    ):
        tkinter_module, filedialog_module, messagebox_module, simpledialog_module, ttk_module = _import_tkinter()
        self._tkinter = tkinter_module
        self._ttk = ttk_module
        self._filedialog = filedialog_module

        self.root = root
        self.controller = controller
        self.enable_polling = enable_polling
        self.poll_interval_ms = poll_interval_ms

        self.ask_save_as = ask_save_as or filedialog_module.asksaveasfilename
        self._uses_native_save_as = ask_save_as is None
        self.ask_open_spo2 = ask_open_spo2 or filedialog_module.askopenfilename
        self.ask_save_html = ask_save_html or filedialog_module.asksaveasfilename
        self.ask_yes_no = ask_yes_no or messagebox_module.askyesno
        self.ask_ok_cancel = ask_ok_cancel or messagebox_module.askokcancel
        self.ask_string = ask_string or simpledialog_module.askstring
        self.show_info = show_info or messagebox_module.showinfo
        self.show_warning = show_warning or messagebox_module.showwarning
        self.show_error = show_error or messagebox_module.showerror
        self.ask_overwrite = ask_overwrite or messagebox_module.askyesno
        self.open_url = open_url or webbrowser.open
        self.about_dialog: Any = None
        self.about_link_button: Any = None
        self.event_defaults_dialog: Any = None
        self.event_defaults_vars: dict[str, Any] = {}

        self.state = DeviceState(connected=False, status_text="Scanning…", device_id=self.controller.get_device_id())
        self.body: Any = None
        self.tree: Any = None
        self.checked_sessions: set[int] = set()
        self.download_button: Any = None
        self.delete_button: Any = None
        self.set_time_button: Any = None
        self.set_id_button: Any = None
        self.convert_button: Any = None
        self.event_defaults_button: Any = None
        self.scan_button: Any = None
        self.progress_bar: Any = None
        self.completed_dialog: Any = None
        self.open_browser_var: Any = None
        self.downloading = False

        self._modal_open = False
        self._scanning = False
        self._destroyed = False
        self._pending_scan_state: DeviceState | None = None
        self._cancel_event: threading.Event | None = None
        self._download_queue: queue.Queue | None = None
        self._scan_queue: queue.Queue | None = None
        self._scan_thread: threading.Thread | None = None
        self._download_thread: threading.Thread | None = None
        self._download_poll_id: Any = None
        self._scan_poll_id: Any = None
        self._poll_timer_id: Any = None
        self._progress_session_label: Any = None
        self._progress_percent_label: Any = None
        self._progress_detail_label: Any = None

        root.title(TITLE)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self._on_close)

        state_to_show = initial_state if initial_state is not None else self.controller.scan()
        self.apply_device_state(state_to_show)
        if self.enable_polling:
            self._schedule_poll()

    # --- lifecycle & polling -------------------------------------------------------
    def _cancel_after(self, timer_id) -> None:
        if timer_id is None:
            return
        try:
            self.root.after_cancel(timer_id)
        except self._tkinter.TclError:
            pass

    def _on_close(self) -> None:
        self._destroyed = True
        self._cancel_after(self._poll_timer_id)
        self._cancel_after(self._scan_poll_id)
        self._cancel_after(self._download_poll_id)
        self._poll_timer_id = None
        self._scan_poll_id = None
        self._download_poll_id = None
        if self._cancel_event is not None:
            self._cancel_event.set()
        self.open_browser_var = None
        self.event_defaults_vars = {}
        self.root.destroy()

    def _schedule_poll(self) -> None:
        if not self.enable_polling or self._destroyed:
            return
        self._cancel_after(self._poll_timer_id)
        self._poll_timer_id = self.root.after(self.poll_interval_ms, self._on_poll_tick)

    def _on_poll_tick(self) -> None:
        self._poll_timer_id = None
        if self._destroyed:
            return
        if not self.downloading and not self._modal_open and not self._scanning:
            if self.controller.poll_snapshot_changed():
                self.refresh_device(blocking=False)
        self._schedule_poll()

    def _call_modal(self, dialog_function: Callable, *args, **kwargs):
        previous_modal = self._modal_open
        self._modal_open = True
        try:
            return dialog_function(*args, **kwargs)
        finally:
            self._modal_open = previous_modal
            if not self._modal_open:
                self._apply_pending_scan_state()

    def _apply_pending_scan_state(self) -> None:
        if self._destroyed or self.downloading or self._modal_open:
            return
        if self._pending_scan_state is None:
            return
        pending_state = self._pending_scan_state
        self._pending_scan_state = None
        self.apply_device_state(pending_state)

    def _reset_page(self, min_width: int = 680):
        if self.body is not None:
            self.body.destroy()
        self.root.minsize(min_width, 0)
        self.body = self._ttk.Frame(self.root, padding=(18, 14, 18, 14))
        self.body.pack(fill="both", expand=True)
        return self.body

    # --- device refresh & screen 2.1 -----------------------------------------------
    def refresh_device(self, blocking: bool = False) -> None:
        """Scan for device state synchronously (tests/post-action) or in a worker thread."""
        if self.downloading or self._destroyed:
            return
        if blocking:
            refreshed = self.controller.scan()
            self.apply_device_state(refreshed)
            return
        if self._scanning:
            return
        self._scanning = True
        scan_queue: queue.Queue = queue.Queue()
        self._scan_queue = scan_queue

        def worker() -> None:
            try:
                result = self.controller.scan()
            except Exception:
                result = DeviceState(
                    connected=False,
                    status_text=STATUS_NOT_DETECTED,
                    device_id=self.controller.get_device_id(),
                )
            scan_queue.put(result)

        scan_thread = threading.Thread(target=worker, name="fiedle400-wizard-scan", daemon=True)
        self._scan_thread = scan_thread
        scan_thread.start()
        self._scan_poll_id = self.root.after(QUEUE_POLL_INTERVAL_MS, self._drain_scan_queue)

    def _drain_scan_queue(self) -> None:
        self._scan_poll_id = None
        if self._destroyed or self._scan_queue is None:
            self._scanning = False
            return
        try:
            result = self._scan_queue.get_nowait()
        except queue.Empty:
            self._scan_poll_id = self.root.after(QUEUE_POLL_INTERVAL_MS, self._drain_scan_queue)
            return
        self._scanning = False
        self._scan_queue = None
        if self.downloading:
            return
        if self._modal_open:
            self._pending_scan_state = result
            return
        self._pending_scan_state = None
        self.apply_device_state(result)

    def _update_download_button(self) -> None:
        if self.download_button is None:
            return
        if (
            not self.downloading
            and self.state.connected
            and self.state.sessions
            and self.checked_sessions
        ):
            self.download_button.configure(state="normal")
        else:
            self.download_button.configure(state="disabled")

    def toggle_session(self, session_id: int) -> None:
        """Toggle checkbox selection for one session ID and update Download button state."""
        if session_id in self.checked_sessions:
            self.checked_sessions.remove(session_id)
        else:
            self.checked_sessions.add(session_id)
        if self.tree is not None and self.tree.exists(str(session_id)):
            current_values = list(self.tree.item(str(session_id), "values"))
            current_values[0] = CHECKED if session_id in self.checked_sessions else UNCHECKED
            self.tree.item(str(session_id), values=current_values)
        self._update_download_button()

    def _on_tree_click(self, event) -> str | None:
        if self.tree is None:
            return None
        region = self.tree.identify_region(event.x, event.y)
        column = self.tree.identify_column(event.x)
        if region == "cell" and column == "#1":
            item_id = self.tree.identify_row(event.y)
            if item_id:
                self.toggle_session(int(item_id))
                return "break"
        return None

    def _on_tree_space(self, _event) -> str | None:
        if self.tree is None:
            return None
        targets = self.tree.selection()
        if not targets:
            focused = self.tree.focus()
            targets = (focused,) if focused else ()
        for item_id in targets:
            if item_id:
                self.toggle_session(int(item_id))
        return "break"

    def _build_device_panel(self, page, state: DeviceState) -> None:
        ttk = self._ttk
        device_box = ttk.LabelFrame(page, text="Device", padding=(10, 6))
        device_box.pack(fill="x")
        device_box.columnconfigure(3, weight=1)

        ttk.Label(device_box, text="Status:", style="Muted.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 6), pady=1
        )
        ttk.Label(device_box, text=state.status_text).grid(
            row=0, column=1, columnspan=3, sticky="w", pady=1
        )

        if state.connected:
            detail_rows = (
                ("Port", state.port),
                ("Model", state.model),
                ("Firmware", state.firmware),
                ("Serial", state.serial),
                ("Clock", state.clock_text),
                ("ID", state.device_id),
            )
        else:
            self.scan_button = ttk.Button(
                device_box,
                text="Scan",
                command=lambda: self.refresh_device(blocking=False),
            )
            self.scan_button.grid(row=0, column=4, sticky="e", padx=(12, 0), pady=1)
            detail_rows = (
                ("Port", "—"),
                ("Model", "—"),
                ("Firmware", "—"),
                ("Serial", "—"),
                ("Clock", "—"),
                ("ID", "—"),
            )

        for index, (label, value) in enumerate(detail_rows):
            ttk.Label(device_box, text=f"{label}:", style="Muted.TLabel").grid(
                row=1 + index // 2, column=(index % 2) * 2, sticky="w", padx=(0, 6), pady=1
            )
            ttk.Label(device_box, text=value).grid(
                row=1 + index // 2, column=(index % 2) * 2 + 1, sticky="w", padx=(0, 28), pady=1
            )

        if state.connected and state.model_warning:
            ttk.Label(
                device_box,
                text=state.model_warning,
                style="Muted.TLabel",
                wraplength=620,
                justify="left",
            ).grid(row=4, column=0, columnspan=5, sticky="w", pady=(6, 0))

    def _build_recordings_tree(self, page, state: DeviceState) -> None:
        ttk = self._ttk
        recordings_box = ttk.LabelFrame(page, text="Recordings", padding=(10, 8))
        recordings_box.pack(fill="both", expand=True, pady=(10, 0))

        columns = (
            ("sel", "", 36, "center"),
            ("id", "#", 44, "center"),
            ("start", "Start", 240, "w"),
            ("duration", "Duration", 120, "e"),
        )
        self.tree = ttk.Treeview(
            recordings_box,
            columns=[column[0] for column in columns],
            show="headings",
            height=4,
            selectmode="extended",
        )
        for key, heading, width, anchor in columns:
            self.tree.heading(key, text=heading, anchor=anchor)
            self.tree.column(key, width=width, minwidth=width, anchor=anchor, stretch=(key == "start"))

        if state.connected:
            if state.sessions:
                for session in state.sessions:
                    mark = CHECKED if session.session_id in self.checked_sessions else UNCHECKED
                    self.tree.insert(
                        "",
                        "end",
                        iid=str(session.session_id),
                        values=(
                            mark,
                            str(session.session_id),
                            format_session_start(session),
                            format_duration_clock(session.duration_seconds),
                        ),
                    )
                self.tree.bind("<Button-1>", self._on_tree_click)
                self.tree.bind("<space>", self._on_tree_space)
            else:
                ttk.Label(
                    recordings_box,
                    text="No recorded sessions found in device memory.",
                    style="Muted.TLabel",
                ).pack(anchor="w", pady=(6, 0))
        self.tree.pack(fill="both", expand=True)

    def _build_action_footer(self, page, state: DeviceState) -> None:
        ttk = self._ttk
        footer = ttk.Frame(page)
        footer.pack(side="bottom", fill="x", pady=(12, 0))

        row_one = ttk.Frame(footer)
        row_one.pack(fill="x")
        self.download_button = ttk.Button(
            row_one,
            text="Download selected",
            style="Accent.TButton",
            command=self.start_download_flow,
        )
        self.download_button.pack(side="left")

        row_two = ttk.Frame(footer)
        row_two.pack(fill="x", pady=(8, 0))
        delete_state = "normal" if (state.connected and state.can_erase) else "disabled"
        set_time_state = "normal" if (state.connected and state.can_set_time) else "disabled"
        set_id_state = "normal" if (state.connected and state.can_set_device_id) else "disabled"

        self.delete_button = ttk.Button(
            row_two,
            text="Delete recordings",
            state=delete_state,
            command=self.open_delete_dialog,
        )
        self.delete_button.pack(side="left")
        self.set_time_button = ttk.Button(
            row_two,
            text="Set device time",
            state=set_time_state,
            command=self.open_set_time_dialog,
        )
        self.set_time_button.pack(side="left", padx=(8, 0))
        self.set_id_button = ttk.Button(
            row_two,
            text="Set ID",
            state=set_id_state,
            command=self.open_set_id_dialog,
        )
        self.set_id_button.pack(side="left", padx=(8, 0))

        row_three = ttk.Frame(footer)
        row_three.pack(fill="x", pady=(8, 0))
        self.convert_button = ttk.Button(
            row_three,
            text="Convert SpO2 file to HTML",
            command=self.start_convert_flow,
        )
        self.convert_button.pack(side="left")
        self.event_defaults_button = ttk.Button(
            row_three,
            text="Event defaults",
            command=self.open_event_defaults_dialog,
        )
        self.event_defaults_button.pack(side="left", padx=(8, 0))

        row_four = ttk.Frame(footer)
        row_four.pack(fill="x", pady=(18, 0))
        ttk.Button(row_four, text="Quit", command=self._on_close).pack(side="right")
        ttk.Button(row_four, text="About", command=self.open_about_dialog).pack(side="right", padx=(0, 8))

    def apply_device_state(self, state: DeviceState, preserve_selection: bool = False) -> None:
        """Render the main window (2.1) for the supplied DeviceState."""
        ttk = self._ttk
        self._pending_scan_state = None
        self.state = state
        available_ids = {session.session_id for session in state.sessions}
        if preserve_selection:
            self.checked_sessions = {session_id for session_id in self.checked_sessions if session_id in available_ids}
        else:
            self.checked_sessions = set(available_ids) if state.connected else set()

        self.progress_bar = None
        self._progress_session_label = None
        self._progress_percent_label = None
        self._progress_detail_label = None
        self.scan_button = None

        page = self._reset_page(min_width=680)

        top = ttk.Frame(page)
        top.pack(fill="x", pady=(0, 10))
        ttk.Label(top, text=TITLE, style="Heading.TLabel").pack(side="left")

        self._build_device_panel(page, state)
        self._build_recordings_tree(page, state)
        self._build_action_footer(page, state)
        self._update_download_button()

    # --- screen 2.2 + 2.3 + 2.4: download ------------------------------------------
    def start_download_flow(self) -> None:
        """Open Save As (2.2) and launch the background download (2.3)."""
        if self.downloading or not self.state.connected:
            return
        selected_sessions = [
            session for session in self.state.sessions if session.session_id in self.checked_sessions
        ]
        if not selected_sessions:
            return

        initial_directory, initial_filename = self.controller.default_save_dialog_target(
            selected_sessions, extension="html"
        )
        selected_type = (
            self._tkinter.StringVar(master=self.root, value="HTML report")
            if self._uses_native_save_as
            else None
        )
        options = {
            "parent": self.root,
            "title": "Save recordings",
            "defaultextension": ".html",
            "initialdir": initial_directory,
            "initialfile": initial_filename,
            "filetypes": SAVE_FILETYPES,
            "confirmoverwrite": True,
        }
        if selected_type is not None:
            options["typevariable"] = selected_type

        chosen_path = self._call_modal(self.ask_save_as, **options)
        if not chosen_path:
            return

        if selected_type is not None:
            swapped_path = _sync_extension_with_type(chosen_path, selected_type.get())
            if swapped_path != chosen_path:
                if os.path.exists(swapped_path):
                    overwrite_ok = self._call_modal(
                        self.ask_overwrite,
                        "Confirm Save As",
                        f"{os.path.basename(swapped_path)} already exists.\nDo you want to replace it?",
                        icon="warning",
                        default="no",
                        parent=self.root,
                    )
                    if not overwrite_ok:
                        return
                chosen_path = swapped_path

        self.controller.remember_save_directory(chosen_path)
        self._start_download(selected_sessions, chosen_path)

    def _start_download(self, selected_sessions, target_path: str) -> None:
        ttk = self._ttk
        self.downloading = True
        self._cancel_event = threading.Event()
        download_queue: queue.Queue = queue.Queue()
        self._download_queue = download_queue

        total_sessions = len(selected_sessions)
        total_records = sum(max(session.record_count, 0) for session in selected_sessions)

        page = self._reset_page(min_width=580)
        self.tree = None
        self.download_button = None
        self.delete_button = None
        self.set_time_button = None
        self.set_id_button = None
        self.convert_button = None
        self.event_defaults_button = None
        self.scan_button = None

        ttk.Label(page, text="Downloading…", style="Heading.TLabel").pack(anchor="w", pady=(0, 12))
        self._progress_session_label = ttk.Label(
            page,
            text=f"Recording 1 of {total_sessions}  (starting…)",
        )
        self._progress_session_label.pack(anchor="w")

        progress_row = ttk.Frame(page)
        progress_row.pack(fill="x", pady=(6, 8))
        self.progress_bar = ttk.Progressbar(progress_row, mode="determinate", maximum=100, value=0)
        self.progress_bar.pack(side="left", fill="x", expand=True)
        self._progress_percent_label = ttk.Label(progress_row, text="0%", width=5, anchor="e")
        self._progress_percent_label.pack(side="right", padx=(8, 0))

        self._progress_detail_label = ttk.Label(
            page,
            text=f"Current: 0 / 0 records (0%)  ·  Total: 0 / {total_records:,} records",
            style="Muted.TLabel",
        )
        self._progress_detail_label.pack(anchor="w")

        footer = ttk.Frame(page)
        footer.pack(side="bottom", fill="x", pady=(18, 0))
        ttk.Button(footer, text="Cancel", command=self.cancel_download).pack(side="right")

        cancel_event = self._cancel_event

        def worker() -> None:
            try:
                outcome = self.controller.download_sessions(
                    selected_sessions,
                    target_path=target_path,
                    on_progress=lambda progress: download_queue.put(("progress", progress)),
                    cancel_event=cancel_event,
                )
            except Exception as error:
                outcome = DownloadOutcome(
                    ok=False,
                    cancelled=False,
                    saved_path=None,
                    finished_count=0,
                    warnings=[],
                    error_message=str(error),
                )
            download_queue.put(("done", outcome))

        download_thread = threading.Thread(target=worker, name="fiedle400-wizard-download", daemon=True)
        self._download_thread = download_thread
        download_thread.start()
        self._download_poll_id = self.root.after(QUEUE_POLL_INTERVAL_MS, self._drain_download_queue)

    def _update_progress_view(self, progress: DownloadProgress) -> None:
        if self._progress_session_label is not None:
            self._progress_session_label.configure(
                text=(
                    f"Recording {progress.session_index} of {progress.session_total}  "
                    f"({progress.session_start_text}, duration {progress.session_duration_text})"
                )
            )
        if self.progress_bar is not None:
            self.progress_bar.configure(value=progress.percent)
        if self._progress_percent_label is not None:
            self._progress_percent_label.configure(text=f"{progress.percent}%")
        if self._progress_detail_label is not None:
            current_percent = (
                min(100, max(0, int(round((progress.current_records * 100) / progress.current_target))))
                if progress.current_target > 0
                else 0
            )
            self._progress_detail_label.configure(
                text=(
                    f"Current: {progress.current_records:,} / {progress.current_target:,} "
                    f"records ({current_percent}%)  ·  "
                    f"Total: {progress.overall_records:,} / {progress.overall_target:,} records"
                )
            )

    def _drain_download_queue(self) -> None:
        self._download_poll_id = None
        if self._destroyed or self._download_queue is None:
            return
        finished_outcome: DownloadOutcome | None = None
        while True:
            try:
                event_type, payload = self._download_queue.get_nowait()
            except queue.Empty:
                break
            if event_type == "progress":
                self._update_progress_view(payload)
            elif event_type == "done":
                finished_outcome = payload
        if finished_outcome is not None:
            self._download_queue = None
            self._handle_download_outcome(finished_outcome)
        else:
            self._download_poll_id = self.root.after(QUEUE_POLL_INTERVAL_MS, self._drain_download_queue)

    def cancel_download(self) -> None:
        """Signal the background download thread to stop after saving completed sessions."""
        if self._cancel_event is not None:
            self._cancel_event.set()

    def _handle_download_outcome(self, outcome: DownloadOutcome) -> None:
        self.downloading = False
        self._cancel_event = None

        if outcome.cancelled and outcome.saved_path is None and not outcome.error_message:
            self.apply_device_state(self.state)
            return

        if not outcome.ok:
            self._call_modal(
                self.show_error,
                "Download failed",
                outcome.error_message or "Download failed.",
                parent=self.root,
            )
            refreshed = self.controller.scan()
            self.apply_device_state(refreshed)
            return

        warning_text = "\n\n".join(
            warning.strip() for warning in outcome.warnings if warning and warning.strip()
        )
        saved_path = outcome.saved_path or ""
        filename = os.path.basename(saved_path)
        is_html = filename.lower().endswith(".html")
        self.open_completed_dialog(
            title="Download completed",
            heading="Download completed",
            filename=filename,
            show_browser_checkbox=is_html,
            saved_path=saved_path,
            warning_text=warning_text,
            on_close=lambda: self.apply_device_state(self.state),
        )

    # --- screen 2.5: delete recordings ---------------------------------------------
    def open_delete_dialog(self) -> None:
        count = len(self.state.sessions)
        noun = "recording" if count == 1 else "recordings"
        confirmed = self._call_modal(
            self.ask_yes_no,
            "Delete recordings",
            "Delete all recordings from the device?",
            icon="warning",
            default="no",
            detail=(
                "The device cannot delete individual recordings.\n"
                f"All {count} stored {noun} will be permanently removed."
            ),
            parent=self.root,
        )
        if not confirmed:
            return

        erase_ok, refreshed = self.controller.delete_all_recordings()
        self.apply_device_state(refreshed)
        if not erase_ok:
            if not refreshed.connected:
                self._call_modal(
                    self.show_error,
                    "Delete recordings",
                    f"Could not delete recordings: {refreshed.status_text}",
                    parent=self.root,
                )
            else:
                self._call_modal(
                    self.show_warning,
                    "Delete recordings",
                    "Some recordings are still listed on the device after the erase.",
                    parent=self.root,
                )

    # --- screen 2.6: set device time -----------------------------------------------
    def open_set_time_dialog(self) -> None:
        confirmed = self._call_modal(
            self.ask_ok_cancel,
            "Set device time",
            "Sync device clock to system time?",
            parent=self.root,
        )
        if not confirmed:
            return

        sync_ok, error_message = self.controller.sync_device_time()
        if not sync_ok:
            self._call_modal(
                self.show_error,
                "Set device time",
                error_message or "Failed to set device time.",
                parent=self.root,
            )
            return

        refreshed = self.controller.scan()
        self.apply_device_state(refreshed, preserve_selection=True)

    # --- screen 2.7: set Device ID -------------------------------------------------
    def open_set_id_dialog(self) -> None:
        entered = self._call_modal(
            self.ask_string,
            "Set ID",
            "ID (1–7 chars: A–Z, a–z, 0–9, space, _, -, +):",
            initialvalue=self.state.device_id,
            parent=self.root,
        )
        if entered is None:
            return

        try:
            protocol.validate_device_id(entered)
        except ValueError as error:
            self._call_modal(
                self.show_error,
                "Set ID",
                str(error),
                parent=self.root,
            )
            return

        ok, _updated_id, error_message = self.controller.set_device_id(entered)
        if not ok:
            self._call_modal(
                self.show_error,
                "Set ID",
                error_message or "Failed to set Device ID.",
                parent=self.root,
            )
            return

        refreshed = self.controller.scan()
        self.apply_device_state(refreshed, preserve_selection=True)

    # --- screen 2.8: convert SpO2 file to HTML -------------------------------------
    def start_convert_flow(self) -> None:
        initial_directory = self.controller.default_open_directory()
        source_path = self._call_modal(
            self.ask_open_spo2,
            parent=self.root,
            title="Select SpO2 file",
            initialdir=initial_directory,
            filetypes=OPEN_SPO2_FILETYPES,
        )
        if not source_path:
            return

        target_directory, target_filename = self.controller.suggest_converted_html_target(source_path)
        target_path = self._call_modal(
            self.ask_save_html,
            parent=self.root,
            title="Save HTML report",
            initialdir=target_directory,
            initialfile=target_filename,
            defaultextension=".html",
            filetypes=SAVE_HTML_FILETYPES,
            confirmoverwrite=True,
        )
        if not target_path:
            return

        try:
            saved_path = self.controller.convert_spo2_to_html(source_path, target_path)
        except Exception as error:
            self._call_modal(
                self.show_error,
                "Conversion failed",
                str(error),
                parent=self.root,
            )
            return

        self.open_completed_dialog(
            title="Convert SpO2 file to HTML",
            heading="Conversion completed",
            filename=os.path.basename(saved_path),
            show_browser_checkbox=True,
            saved_path=saved_path,
            warning_text="",
            on_close=lambda: self.apply_device_state(self.state, preserve_selection=True),
        )

    # --- screen 2.10: event defaults -----------------------------------------------
    def _close_event_defaults_dialog(self) -> None:
        dialog = self.event_defaults_dialog
        self.event_defaults_dialog = None
        self.event_defaults_vars = {}
        if dialog is not None:
            dialog.destroy()
        self._modal_open = False
        self._apply_pending_scan_state()

    def _reset_event_defaults_fields(self) -> None:
        for key, default_value in config.DEFAULT_EVENT_PARAMETERS.items():
            field_var = self.event_defaults_vars.get(key)
            if field_var is not None:
                field_var.set(str(default_value))

    def _save_event_defaults(self) -> None:
        parsed: dict[str, int] = {}
        for key, (_default_value, minimum, maximum, label) in config.EVENT_PARAMETER_SPECS.items():
            field_var = self.event_defaults_vars.get(key)
            raw_text = field_var.get().strip() if field_var is not None else ""
            try:
                parsed[key] = int(raw_text)
            except ValueError:
                self._call_modal(
                    self.show_error,
                    "Event defaults",
                    f"{label} must be an integer between {minimum} and {maximum}.",
                    parent=self.event_defaults_dialog or self.root,
                )
                return

        try:
            self.controller.set_event_parameters(**parsed)
        except (ValueError, OSError) as error:
            self._call_modal(
                self.show_error,
                "Event defaults",
                str(error),
                parent=self.event_defaults_dialog or self.root,
            )
            return

        self._close_event_defaults_dialog()

    def open_event_defaults_dialog(self) -> None:
        """Open the modal Event defaults configuration dialog."""
        if self.event_defaults_dialog is not None:
            self.event_defaults_dialog.lift()
            return

        ttk = self._ttk
        self._modal_open = True
        dialog = self._tkinter.Toplevel(self.root)
        dialog.title("Event defaults")
        dialog.resizable(False, False)
        if self.root.winfo_viewable():
            dialog.transient(self.root)
            try:
                dialog.grab_set()
            except self._tkinter.TclError:
                pass
        self.event_defaults_dialog = dialog

        current_parameters = self.controller.get_event_parameters()
        self.event_defaults_vars = {
            key: self._tkinter.StringVar(master=dialog, value=str(current_parameters[key]))
            for key in config.EVENT_PARAMETER_SPECS
        }

        frame = ttk.Frame(dialog, padding=16)
        frame.pack(fill="both", expand=True)

        desat_box = ttk.LabelFrame(frame, text="Desaturation event", padding=(10, 8))
        desat_box.pack(fill="x")
        desat_fields = (
            (
                "desat_drop",
                f"Fall of at least ({config.DESAT_DROP_MIN}–{config.DESAT_DROP_MAX} %):",
            ),
            (
                "desat_min_time",
                f"Minimum duration ({config.DESAT_MIN_TIME_MIN}–{config.DESAT_MIN_TIME_MAX} s; max {desaturation.MAX_TIME} s fixed):",
            ),
            (
                "desat_criteria",
                f"Severe if under ({config.DESAT_CRITERIA_MIN}–{config.DESAT_CRITERIA_MAX} %):",
            ),
        )
        first_entry = None
        for row_index, (key, label_text) in enumerate(desat_fields):
            ttk.Label(desat_box, text=label_text).grid(row=row_index, column=0, sticky="w", padx=(0, 12), pady=3)
            entry = ttk.Entry(desat_box, textvariable=self.event_defaults_vars[key], width=8, justify="right")
            entry.grid(row=row_index, column=1, sticky="e", pady=3)
            if first_entry is None:
                first_entry = entry
        desat_box.columnconfigure(0, weight=1)

        pulse_box = ttk.LabelFrame(frame, text="Pulse-rate event", padding=(10, 8))
        pulse_box.pack(fill="x", pady=(10, 0))
        pulse_fields = (
            (
                "pulse_drop",
                f"Fall of at least ({config.PULSE_DROP_MIN}–{config.PULSE_DROP_MAX} bpm):",
            ),
            (
                "pulse_min_time",
                f"Minimum duration ({config.PULSE_MIN_TIME_MIN}–{config.PULSE_MIN_TIME_MAX} s; max {desaturation.MAX_TIME} s fixed):",
            ),
        )
        for row_index, (key, label_text) in enumerate(pulse_fields):
            ttk.Label(pulse_box, text=label_text).grid(row=row_index, column=0, sticky="w", padx=(0, 12), pady=3)
            ttk.Entry(pulse_box, textvariable=self.event_defaults_vars[key], width=8, justify="right").grid(
                row=row_index, column=1, sticky="e", pady=3
            )
        pulse_box.columnconfigure(0, weight=1)

        button_row = ttk.Frame(frame)
        button_row.pack(fill="x", pady=(14, 0))
        ttk.Button(button_row, text="Reset defaults", command=self._reset_event_defaults_fields).pack(side="left")
        ttk.Button(button_row, text="Cancel", command=self._close_event_defaults_dialog).pack(side="right")
        ttk.Button(
            button_row,
            text="Save",
            style="Accent.TButton",
            command=self._save_event_defaults,
        ).pack(side="right", padx=(0, 8))

        if first_entry is not None:
            first_entry.focus_set()
        dialog.bind("<Return>", lambda _event: self._save_event_defaults())
        dialog.bind("<Escape>", lambda _event: self._close_event_defaults_dialog())
        dialog.protocol("WM_DELETE_WINDOW", self._close_event_defaults_dialog)

    # --- About & completed modal ---------------------------------------------------
    def _close_about_dialog(self) -> None:
        dialog = self.about_dialog
        self.about_dialog = None
        self.about_link_button = None
        if dialog is not None:
            dialog.destroy()
        self._modal_open = False
        self._apply_pending_scan_state()

    def open_about_dialog(self) -> None:
        if self.about_dialog is not None:
            self.about_dialog.lift()
            return
        ttk = self._ttk
        self._modal_open = True
        dialog = self._tkinter.Toplevel(self.root)
        dialog.title("About fiedle400")
        dialog.resizable(False, False)
        dialog.transient(self.root)
        self.about_dialog = dialog

        frame = ttk.Frame(dialog, padding=18)
        frame.pack(fill="both", expand=True)

        ttk.Label(frame, text=f"fiedle400 v{__version__}", font=("TkDefaultFont", 11, "bold")).pack(
            anchor="w", pady=(0, 6)
        )
        link = self._tkinter.Button(
            frame,
            text=PROJECT_URL,
            fg=LINK_COLOR,
            activeforeground=LINK_COLOR,
            relief="flat",
            borderwidth=0,
            highlightthickness=0,
            padx=0,
            pady=0,
            cursor="hand2",
            font=("TkDefaultFont", 10, "underline"),
            command=lambda: self.open_url(PROJECT_WEB_URL),
        )
        link.pack(anchor="w", pady=(0, 14))
        self.about_link_button = link

        ok_button = ttk.Button(frame, text="OK", command=self._close_about_dialog)
        ok_button.pack(anchor="center")
        ok_button.focus_set()

        dialog.bind("<Return>", lambda _event: self._close_about_dialog())
        dialog.bind("<Escape>", lambda _event: self._close_about_dialog())
        dialog.protocol("WM_DELETE_WINDOW", self._close_about_dialog)
        try:
            dialog.grab_set()
        except self._tkinter.TclError:
            pass

    def _build_completed_dialog_body(
        self,
        dialog,
        heading: str,
        filename: str,
        show_browser_checkbox: bool,
        warning_text: str,
    ):
        ttk = self._ttk
        frame = ttk.Frame(dialog, padding=(16, 14, 18, 12))
        frame.pack(fill="both", expand=True)

        icon_name = "::tk::icons::warning" if warning_text else "::tk::icons::information"
        icon = _ensure_tk_icon(self.root, self._tkinter, icon_name)

        row_count = 2 + (1 if warning_text else 0) + (1 if show_browser_checkbox else 0)
        if icon:
            ttk.Label(frame, image=icon).grid(
                row=0, column=0, rowspan=row_count, sticky="n", padx=(0, 14), pady=(0, 8)
            )
        ttk.Label(frame, text=heading, font="TkCaptionFont").grid(row=0, column=1, sticky="w")
        ttk.Label(frame, text=filename, font="TkDefaultFont").grid(
            row=1, column=1, sticky="w", pady=(6, 8 if (warning_text or show_browser_checkbox) else 12)
        )

        next_row = 2
        if warning_text:
            ttk.Label(
                frame,
                text=warning_text,
                font="TkDefaultFont",
                wraplength=460,
                justify="left",
            ).grid(
                row=next_row,
                column=1,
                sticky="w",
                pady=(0, 8 if show_browser_checkbox else 12),
            )
            next_row += 1

        self.open_browser_var = (
            self._tkinter.BooleanVar(master=dialog, value=False)
            if show_browser_checkbox
            else None
        )
        if show_browser_checkbox:
            ttk.Checkbutton(
                frame,
                text="Open HTML in browser",
                variable=self.open_browser_var,
            ).grid(row=next_row, column=1, sticky="w", pady=(0, 12))
            next_row += 1

        return frame, next_row

    def _close_completed_dialog(
        self,
        dialog,
        saved_path: str | None,
        on_close: Callable[[], None] | None,
        allow_open: bool,
    ) -> None:
        should_open = (
            allow_open
            and self.open_browser_var is not None
            and bool(self.open_browser_var.get())
            and bool(saved_path)
        )
        dialog.destroy()
        self.open_browser_var = None
        self.completed_dialog = None
        self._modal_open = False
        if should_open and saved_path:
            self.controller.open_in_browser(saved_path)
        if self._pending_scan_state is not None:
            self._apply_pending_scan_state()
        elif on_close is not None:
            on_close()

    def open_completed_dialog(
        self,
        title: str,
        heading: str,
        filename: str,
        show_browser_checkbox: bool,
        saved_path: str | None = None,
        warning_text: str = "",
        on_close: Callable[[], None] | None = None,
    ) -> None:
        """Open the modal completion dialog with an optional unchecked browser checkbox."""
        ttk = self._ttk
        self._modal_open = True

        dialog = self._tkinter.Toplevel(self.root)
        dialog.title(title)
        dialog.resizable(False, False)
        if self.root.winfo_viewable():
            dialog.transient(self.root)
            try:
                dialog.grab_set()
            except self._tkinter.TclError:
                pass
        self.completed_dialog = dialog

        frame, next_row = self._build_completed_dialog_body(
            dialog, heading, filename, show_browser_checkbox, warning_text
        )

        closed = {"done": False}

        def close_dialog(allow_open: bool = False) -> None:
            if closed["done"]:
                return
            closed["done"] = True
            self._close_completed_dialog(dialog, saved_path, on_close, allow_open)

        ok_button = ttk.Button(frame, text="OK", width=10, command=lambda: close_dialog(allow_open=True))
        ok_button.grid(row=next_row, column=0, columnspan=2)
        ok_button.focus_set()
        dialog.bind("<Return>", lambda _event: ok_button.invoke())
        dialog.protocol("WM_DELETE_WINDOW", lambda: close_dialog(allow_open=False))


def run_wizard_gui(args) -> int:
    """Create the Tk root window, detach any owned Windows console, and run the GUI."""
    tkinter_module, _filedialog, _messagebox, _simpledialog, ttk_module = _import_tkinter()
    try:
        root = tkinter_module.Tk()
    except tkinter_module.TclError as error:
        raise GuiUnavailableError(str(error)) from error

    console.detach_owned_console_for_gui()
    _configure_styles(root, ttk_module)
    _configure_linux_file_dialog(root, tkinter_module)
    controller = WizardController(
        device_path=getattr(args, "device", None),
        backend=getattr(args, "backend", None),
        verbose=getattr(args, "verbose", 0),
    )
    WizardApp(root, controller)
    root.mainloop()
    return 0
