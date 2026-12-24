#!/usr/bin/env python3
"""Clickable mockup of the tkinter wizard matching docs/WIZARD_UI.md (P127).

No device access and no files written to disk.

Usage:
    python3 scripts/wizard_gui_mockup.py                       # start at the main window
    python3 scripts/wizard_gui_mockup.py --screen disconnected # preview disconnected state
    python3 scripts/wizard_gui_mockup.py --screen downloading  # preview progress screen
    python3 scripts/wizard_gui_mockup.py --model po250         # preview PO-250 button states
    python3 scripts/wizard_gui_mockup.py --theme clam          # try another ttk theme

Standard library only (tkinter.ttk); needs python3-tk on Linux distros that split it out.
"""

import argparse
import os
import sys
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, simpledialog, ttk

try:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from fiedle400 import __version__ as VERSION
except Exception:
    VERSION = "0.5.15"

TITLE = "Fiedle400 Downloader"
PROJECT_URL = "github.com/psytrap/fiedle400"
NOT_REPORTED = "not reported by the device"
CHECKED = "☑"
UNCHECKED = "☐"
SCREENS = ("device", "disconnected", "downloading")
MODELS = ("po400", "po250")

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
DEFAULT_SAVE_FILENAME = "user_2026-10-18T224107_2026-10-19T230540.html"

SAMPLE_SESSIONS = (
    (1, "2026-10-18 22:41:07", "07:52:13", 28333),
    (2, "2026-10-19 23:05:40", "06:14:58", 22498),
)


class Mockup:
    def __init__(
        self,
        root,
        start="device",
        model="po400",
        ask_save_as=None,
        ask_open_spo2=None,
        ask_save_html=None,
        ask_yes_no=None,
        ask_ok_cancel=None,
        ask_string=None,
        show_info=None,
        show_error=None,
    ):
        self.root = root
        self.model = model
        self.body = None
        self.current_screen = start
        self.sessions = list(SAMPLE_SESSIONS)
        self.checked_sessions = {session[0] for session in self.sessions}
        self.clock_text = NOT_REPORTED
        self.device_id = "user"
        self.tree = None
        self.download_button = None
        self.delete_button = None
        self.set_time_button = None
        self.set_id_button = None
        self.convert_button = None
        self.progress_bar = None
        self.completed_dialog = None
        self.open_browser_var = None
        self._download_timer = None
        self._pending_save_path = DEFAULT_SAVE_FILENAME

        self.ask_save_as = ask_save_as or filedialog.asksaveasfilename
        self.ask_open_spo2 = ask_open_spo2 or filedialog.askopenfilename
        self.ask_save_html = ask_save_html or filedialog.asksaveasfilename
        self.ask_yes_no = ask_yes_no or messagebox.askyesno
        self.ask_ok_cancel = ask_ok_cancel or messagebox.askokcancel
        self.ask_string = ask_string or simpledialog.askstring
        self.show_info = show_info or messagebox.showinfo
        self.show_error = show_error or messagebox.showerror

        root.title(TITLE)
        root.resizable(False, False)
        getattr(self, "show_" + start)()

    # --- helpers -------------------------------------------------------------------
    def _cancel_download_timer(self):
        if self._download_timer is not None:
            try:
                self.root.after_cancel(self._download_timer)
            except tk.TclError:
                pass
            self._download_timer = None

    def _reset_page(self, min_width=680):
        self._cancel_download_timer()
        if self.body is not None:
            self.body.destroy()
        self.root.minsize(min_width, 0)
        self.body = ttk.Frame(self.root, padding=(18, 14, 18, 14))
        self.body.pack(fill="both", expand=True)
        return self.body

    def _can_erase(self):
        return self.model == "po400"

    def _can_set_time(self):
        return self.model != "po250"

    def _can_set_device_id(self):
        return self.model == "po400"

    def _device_values(self):
        if self.model == "po250":
            return (
                ("Port", "/dev/ttyUSB0"),
                ("Model", "PO-250"),
                ("Firmware", NOT_REPORTED),
                ("Serial", NOT_REPORTED),
                ("Clock", "not read (protocol B)"),
                ("ID", self.device_id),
            )
        return (
            ("Port", "/dev/hidraw3"),
            ("Model", "PO-400"),
            ("Firmware", NOT_REPORTED),
            ("Serial", NOT_REPORTED),
            ("Clock", self.clock_text),
            ("ID", self.device_id),
        )

    def _update_download_button(self):
        if self.download_button is None:
            return
        if self.current_screen == "device" and self.sessions and self.checked_sessions:
            self.download_button.configure(state="normal")
        else:
            self.download_button.configure(state="disabled")

    def toggle_session(self, session_id):
        if session_id in self.checked_sessions:
            self.checked_sessions.remove(session_id)
        else:
            self.checked_sessions.add(session_id)
        if self.tree is not None and self.tree.exists(str(session_id)):
            current_values = list(self.tree.item(str(session_id), "values"))
            current_values[0] = CHECKED if session_id in self.checked_sessions else UNCHECKED
            self.tree.item(str(session_id), values=current_values)
        self._update_download_button()

    def _on_tree_click(self, event):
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

    def _on_tree_space(self, _event):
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

    def _build_main_window(self, connected):
        self.current_screen = "device" if connected else "disconnected"
        page = self._reset_page(min_width=680)

        top = ttk.Frame(page)
        top.pack(fill="x", pady=(0, 10))
        ttk.Label(top, text=TITLE, style="Heading.TLabel").pack(side="left")

        device_box = ttk.LabelFrame(page, text="Device", padding=(10, 6))
        device_box.pack(fill="x")
        if connected:
            ttk.Label(device_box, text="Status:", style="Muted.TLabel").grid(
                row=0, column=0, sticky="w", padx=(0, 6), pady=1
            )
            ttk.Label(device_box, text="Connected").grid(
                row=0, column=1, columnspan=3, sticky="w", pady=1
            )
            rows = self._device_values()
        else:
            device_box.columnconfigure(3, weight=1)
            ttk.Label(device_box, text="Status:", style="Muted.TLabel").grid(
                row=0, column=0, sticky="w", padx=(0, 6), pady=1
            )
            ttk.Label(device_box, text="Not detected — plug in USB and turn device on").grid(
                row=0, column=1, columnspan=3, sticky="w", pady=1
            )
            ttk.Button(device_box, text="Scan", command=self.show_device).grid(
                row=0, column=4, sticky="e", padx=(12, 0), pady=1
            )
            rows = (
                ("Port", "—"),
                ("Model", "—"),
                ("Firmware", "—"),
                ("Serial", "—"),
                ("Clock", "—"),
                ("ID", "—"),
            )

        for index, (label, value) in enumerate(rows):
            ttk.Label(device_box, text=f"{label}:", style="Muted.TLabel").grid(
                row=1 + index // 2, column=(index % 2) * 2, sticky="w", padx=(0, 6), pady=1
            )
            ttk.Label(device_box, text=value).grid(
                row=1 + index // 2, column=(index % 2) * 2 + 1, sticky="w", padx=(0, 28), pady=1
            )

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

        if connected:
            if self.sessions:
                for session_id, start, duration, _records in self.sessions:
                    mark = CHECKED if session_id in self.checked_sessions else UNCHECKED
                    self.tree.insert("", "end", iid=str(session_id), values=(mark, str(session_id), start, duration))
                self.tree.bind("<Button-1>", self._on_tree_click)
                self.tree.bind("<space>", self._on_tree_space)
            else:
                ttk.Label(
                    recordings_box,
                    text="No recorded sessions found in device memory.",
                    style="Muted.TLabel",
                ).pack(anchor="w", pady=(6, 0))
        self.tree.pack(fill="both", expand=True)

        footer = ttk.Frame(page)
        footer.pack(side="bottom", fill="x", pady=(12, 0))

        row1 = ttk.Frame(footer)
        row1.pack(fill="x")
        self.download_button = ttk.Button(
            row1,
            text="Download selected",
            style="Accent.TButton",
            command=self.start_download_flow,
        )
        self.download_button.pack(side="left")

        row2 = ttk.Frame(footer)
        row2.pack(fill="x", pady=(8, 0))
        delete_state = "normal" if (connected and self._can_erase()) else "disabled"
        set_time_state = "normal" if (connected and self._can_set_time()) else "disabled"
        set_id_state = "normal" if (connected and self._can_set_device_id()) else "disabled"

        self.delete_button = ttk.Button(
            row2,
            text="Delete recordings",
            state=delete_state,
            command=self.open_delete_dialog,
        )
        self.delete_button.pack(side="left")
        self.set_time_button = ttk.Button(
            row2,
            text="Set device time",
            state=set_time_state,
            command=self.open_set_time_dialog,
        )
        self.set_time_button.pack(side="left", padx=(8, 0))
        self.set_id_button = ttk.Button(
            row2,
            text="Set ID",
            state=set_id_state,
            command=self.open_set_id_dialog,
        )
        self.set_id_button.pack(side="left", padx=(8, 0))
        self.convert_button = ttk.Button(
            row2,
            text="Convert SpO2 file to HTML",
            command=self.start_convert_flow,
        )
        self.convert_button.pack(side="left", padx=(8, 0))

        row3 = ttk.Frame(footer)
        row3.pack(fill="x", pady=(18, 0))
        ttk.Button(row3, text="Quit", command=self.root.destroy).pack(side="right")
        ttk.Button(row3, text="About", command=self.open_about_dialog).pack(side="right", padx=(0, 8))

        self._update_download_button()

    # --- screens -------------------------------------------------------------------
    def show_device(self):
        self._build_main_window(connected=True)

    def show_disconnected(self):
        self._build_main_window(connected=False)

    def show_downloading(self, animate=False, save_path=DEFAULT_SAVE_FILENAME):
        self.current_screen = "downloading"
        self._pending_save_path = save_path
        page = self._reset_page(min_width=580)

        ttk.Label(page, text="Downloading…", style="Heading.TLabel").pack(anchor="w", pady=(0, 12))
        ttk.Label(page, text="Recording 2 of 2  (2026-10-19 23:05:40, duration 06:14:58)").pack(anchor="w")

        progress_row = ttk.Frame(page)
        progress_row.pack(fill="x", pady=(6, 8))
        progress_value = 10 if animate else 83
        self.progress_bar = ttk.Progressbar(
            progress_row, mode="determinate", maximum=100, value=progress_value
        )
        self.progress_bar.pack(side="left", fill="x", expand=True)
        percent_label = ttk.Label(progress_row, text=f"{progress_value}%", width=5, anchor="e")
        percent_label.pack(side="right", padx=(8, 0))

        status_label = ttk.Label(
            page,
            text="Current: 13,950 / 22,498 records (62%)  ·  Total: 42,283 / 50,831 records",
            style="Muted.TLabel",
        )
        status_label.pack(anchor="w")

        footer = ttk.Frame(page)
        footer.pack(side="bottom", fill="x", pady=(18, 0))
        ttk.Button(footer, text="Cancel", command=self.cancel_download).pack(side="right")

        if animate:
            self._animate_download(progress_value, percent_label, status_label)

    def _animate_download(self, percent, percent_label, status_label):
        next_percent = min(100, percent + 18)
        self.progress_bar.configure(value=next_percent)
        percent_label.configure(text=f"{next_percent}%")
        total_records = 50831
        done_total = int(total_records * next_percent / 100)
        status_label.configure(
            text=f"Current: {done_total:,} / {total_records:,} records ({next_percent}%)  ·  Total: {done_total:,} / {total_records:,} records"
        )
        if next_percent >= 100:
            self._download_timer = None
            self.finish_download(self._pending_save_path)
        else:
            self._download_timer = self.root.after(
                180, self._animate_download, next_percent, percent_label, status_label
            )

    # --- workflows & dialogs -------------------------------------------------------
    def start_download_flow(self):
        selected_type = tk.StringVar(value="HTML report")
        options = {
            "parent": self.root,
            "title": "Save recordings",
            "defaultextension": ".html",
            "initialfile": DEFAULT_SAVE_FILENAME,
            "filetypes": SAVE_FILETYPES,
            "confirmoverwrite": True,
        }
        if self.ask_save_as is filedialog.asksaveasfilename:
            options["typevariable"] = selected_type
        chosen_path = self.ask_save_as(**options)
        if not chosen_path:
            return
        if self.ask_save_as is filedialog.asksaveasfilename:
            chosen_path = _sync_extension_with_type(chosen_path, selected_type.get())
        self.show_downloading(animate=True, save_path=chosen_path)

    def cancel_download(self):
        self._cancel_download_timer()
        self.show_error(
            "Download failed",
            "Download cancelled before completion.",
            parent=self.root,
        )
        self.show_device()

    def finish_download(self, saved_path):
        self._cancel_download_timer()
        filename = os.path.basename(saved_path)
        is_html = filename.lower().endswith(".html")
        self.open_completed_dialog(
            title="Download completed",
            heading="Download completed",
            filename=filename,
            show_browser_checkbox=is_html,
            on_close=self.show_device,
        )

    def open_delete_dialog(self):
        count = len(self.sessions)
        confirmed = self.ask_yes_no(
            "Delete recordings",
            "Delete all recordings from the device?",
            icon="warning",
            default="no",
            detail=(
                "The device cannot delete individual recordings.\n"
                f"All {count} stored recordings will be permanently removed."
            ),
            parent=self.root,
        )
        if confirmed:
            self.sessions = []
            self.checked_sessions.clear()
            self.show_device()

    def open_set_time_dialog(self):
        confirmed = self.ask_ok_cancel(
            "Set device time",
            "Sync device clock to system time?",
            parent=self.root,
        )
        if confirmed:
            self.clock_text = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.show_device()

    def open_set_id_dialog(self):
        entered = self.ask_string(
            "Set ID",
            "ID (1–7 chars: A–Z, a–z, 0–9, space, _, -, +):",
            initialvalue=self.device_id,
            parent=self.root,
        )
        if entered is not None:
            self.device_id = entered.strip() or "user"
            self.show_device()

    def start_convert_flow(self):
        caller = self.current_screen
        source_path = self.ask_open_spo2(
            parent=self.root,
            title="Select SpO2 file",
            filetypes=OPEN_SPO2_FILETYPES,
        )
        if not source_path:
            return
        stem = os.path.splitext(os.path.basename(source_path))[0]
        target_path = self.ask_save_html(
            parent=self.root,
            title="Save HTML report",
            initialdir=os.path.dirname(source_path) or None,
            initialfile=f"{stem}.html",
            defaultextension=".html",
            filetypes=SAVE_HTML_FILETYPES,
            confirmoverwrite=True,
        )
        if not target_path:
            return
        return_callback = self.show_disconnected if caller == "disconnected" else self.show_device
        self.open_completed_dialog(
            title="Convert SpO2 file to HTML",
            heading="Conversion completed",
            filename=os.path.basename(target_path),
            show_browser_checkbox=True,
            on_close=return_callback,
        )

    def open_about_dialog(self):
        self.show_info(
            "About fiedle400",
            f"fiedle400 v{VERSION}\n{PROJECT_URL}",
            parent=self.root,
        )

    def open_completed_dialog(self, title, heading, filename, show_browser_checkbox, on_close):
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.resizable(False, False)
        if self.root.winfo_viewable():
            dialog.transient(self.root)
        self.completed_dialog = dialog

        frame = ttk.Frame(dialog, padding=(16, 14, 18, 12))
        frame.pack(fill="both", expand=True)

        info_icon = _ensure_info_icon(self.root)
        rowspan = 3 if show_browser_checkbox else 2
        if info_icon:
            ttk.Label(frame, image=info_icon).grid(
                row=0, column=0, rowspan=rowspan, sticky="n", padx=(0, 14), pady=(0, 8)
            )
        ttk.Label(frame, text=heading, font="TkCaptionFont").grid(row=0, column=1, sticky="w")
        ttk.Label(frame, text=filename, font="TkDefaultFont").grid(
            row=1, column=1, sticky="w", pady=(6, 8 if show_browser_checkbox else 12)
        )

        self.open_browser_var = tk.BooleanVar(value=False) if show_browser_checkbox else None
        button_row = 2
        if show_browser_checkbox:
            ttk.Checkbutton(
                frame,
                text="Open HTML in browser",
                variable=self.open_browser_var,
            ).grid(row=2, column=1, sticky="w", pady=(0, 12))
            button_row = 3

        def close_dialog():
            dialog.destroy()
            self.completed_dialog = None
            on_close()

        ok_button = ttk.Button(frame, text="OK", width=10, command=close_dialog)
        ok_button.grid(row=button_row, column=0, columnspan=2)
        ok_button.focus_set()
        dialog.bind("<Return>", lambda _event: ok_button.invoke())
        dialog.protocol("WM_DELETE_WINDOW", close_dialog)


def _sync_extension_with_type(path, selected_type):
    extension = TYPE_TO_EXTENSION.get(selected_type)
    if not extension:
        return path
    stem, current_extension = os.path.splitext(path)
    if current_extension.lower() in TYPE_TO_EXTENSION.values() and current_extension.lower() != extension:
        return f"{stem}{extension}"
    return path


def _ensure_info_icon(root):
    icon_name = "::tk::icons::information"
    try:
        if icon_name not in root.tk.call("image", "names"):
            tk_library = root.tk.call("set", "::tk_library")
            root.tk.call("source", os.path.join(tk_library, "icons.tcl"))
        if icon_name in root.tk.call("image", "names"):
            return icon_name
    except tk.TclError:
        return None
    return None


def styles(root, theme):
    style = ttk.Style(root)
    if theme:
        style.theme_use(theme)
    elif sys.platform.startswith("linux") and "clam" in style.theme_names():
        style.theme_use("clam")
    base_font = "TkDefaultFont"
    style.configure("Heading.TLabel", font=(base_font, 14, "bold"))
    style.configure("Muted.TLabel", foreground="#5b6470")
    style.configure("Accent.TButton", font=(base_font, 10, "bold"))
    style.configure("Treeview", rowheight=24)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--screen", choices=SCREENS, default="device")
    parser.add_argument("--model", choices=MODELS, default="po400")
    parser.add_argument("--theme", help="ttk theme (default: native; clam on Linux)")
    args = parser.parse_args(argv)
    try:
        root = tk.Tk()
    except tk.TclError as error:
        print(f"error: no display for tkinter: {error}", file=sys.stderr)
        return 2
    styles(root, args.theme)
    Mockup(root, start=args.screen, model=args.model)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
