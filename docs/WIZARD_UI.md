# 🧭 Wizard UI

UI specification for the tkinter wizard (`P127`; feeds `scripts/wizard_gui_mockup.py` and `P040`).

## 1. Functions

| Function | Description |
| :--- | :--- |
| **Connect & detect device** | Auto-detect supported oximeter (`PO-400`, `PO-300`, `PO-250`) via passive USB snapshot polling, plus inline `Scan` button when disconnected |
| **Inspect device status** | Show connection status, port/backend, detected model, firmware, serial, RTC clock (`"not reported by the device"` when unreported), and Device ID |
| **Set Device ID (`P146`)** | Write the PO-400 Device ID via `0x8F 0x03` (`1–7 chars: A–Z, a–z, 0–9, space, _, -, +`); disabled on `PO-250`/`PO-300` |
| **Set device time** | Synchronize device RTC clock to current system time (`set-time`) |
| **Browse & select recordings** | List stored recordings (running `#`, start time, duration) or empty-memory state; all checked by default, toggle via checkbox column (`#1`) or `Space` (no header select-all checkbox) |
| **Configure output & destination (`P057`)** | Standard Save As file dialog: choose format via file-type filter (`.html` default, `.spo2`, `.csv`, `.json`), pre-filled working directory and ISO filename (`<id>_<start_iso>_<end_iso>.html`) with `_1`/`_2` collision postfix inserted upfront (`P057`) |
| **Download recordings** | Background download with single overall progress bar and current/total recording and record counts, safe cancellation (saving completed recordings), and warning / probe-out alert display |
| **Open HTML in browser** | Optional checkbox on `Download completed` (when saved as `.html`) and `Conversion completed` dialogs, unchecked by default |
| **Convert SpO2 file to HTML** | Pick an existing `.spo2` recording on disk, choose destination via Save As dialog, and write a standalone `.html` viewer page |
| **Event defaults (`P151`)** | Configure and persist default desaturation-event (`drop`, `min_time`, `criteria`) and pulse-rate-event (`drop`, `min_time`) parameters applied to new HTML exports |
| **Erase device memory** | Delete all recordings on `PO-400` (disabled on `PO-250`/`PO-300`) via simple `Yes`/`No` confirmation noting that only all recordings can be deleted at once, plus post-delete verification re-check |
| **CLI-only diagnostics** | Hardware backend checks (`selftest`) — excluded from GUI |

## 2. Screens

### 2.1 Main Window

![Device Connected (tkinter.ttk)](images/wizard-screen-device.png)

![Device Disconnected (tkinter.ttk)](images/wizard-screen-device-disconnected.png)

```text
+----------------------------------------------------------------------------------+
| Fiedle400 Downloader                                                             |
| +- Device ---------------------------------------------------------------------+ |
| | Status:   Connected                                                          | |
| | Port:     /dev/hidraw3          Model:    PO-400                             | |
| | Firmware: not reported by dev.  Serial:   not reported by dev.               | |
| | Clock:    not reported by dev.  ID:       user                               | |
| +------------------------------------------------------------------------------+ |
| +- Recordings -----------------------------------------------------------------+ |
| |     #   Start                                Duration                        | |
| | [x] 1   2026-10-18 22:41:07                  07:52:13                        | |
| | [x] 2   2026-10-19 23:05:40                  06:14:58                        | |
| |     (When empty: "No recorded sessions found in device memory.")             | |
| +------------------------------------------------------------------------------+ |
| [Download selected]                                                              |
| [Delete recordings] [Set device time] [Set ID]                                   |
| [Convert SpO2 file to HTML] [Event defaults]                                     |
|                                                                                  |
|                                                                   [About] [Quit] |
+----------------------------------------------------------------------------------+
```

- `Status` shows `Connected` when ready, a prompt to plug in USB and switch the device on when unplugged/off, or a Linux permission-denied message naming `sudo ./fiedle400_setup-udev.sh` (PO-400 udev rules + `[Y/n]` `dialout` setup for `PO-250`/`PO-300`) when access is denied.
- **Refresh & `[Scan]`:** passive OS enumeration snapshot-diff polling (~1.5 s `root.after`, paused during dialogs/downloads; zero device opens unless `(path, vid, pid, readable)` changes) handles `PO-400` plug-in/power-on/power-off and `fiedle400_setup-udev.sh` permission changes automatically; the device handle is closed while idle on `2.1` and re-opened per action. A `[Scan]` button appears at the right end of the `Status:` row inside `Device` **only when not connected** (hidden when `Status: Connected`; re-shown if an action detects the device powered off or disconnected, covering `PO-250` waking on an already-enumerated `10C4:EA60` serial port).
- `About` opens a dialog showing `fiedle400 v<version>` and `github.com/psytrap/fiedle400`.
- Print `"not reported by the device"` for unreported fields (including PO-400 `0xF2` clock).
- `Recordings` table shows selection checkbox (blank header, no select-all checkbox), `#`, `Start`, and `Duration` (User #1 only — no `User` column). All recordings are checked (`☑`) by default; clicking column `#1` or pressing `Space` toggles selection.
- On `PO-250`/`PO-300`, disable `Delete recordings` (with the `ERASE_REFUSED` note) and `Set ID` (`0x8F 0x03` is PO-400 only); when empty or 0 selected, disable `Download selected`.
- When disconnected, disable device buttons (`Download selected`, `Delete recordings`, `Set device time`, `Set ID`); keep `Convert SpO2 file to HTML`, `Event defaults`, `About`, and `Quit` enabled.

### 2.2 Save Recordings

![Save Recordings (tkinter.filedialog)](images/wizard-screen-save.png)

Uses the native/Tk `Save As` dialog (`tkinter.filedialog.asksaveasfilename`), opened directly by `Download selected` on `2.1` (`Cancel` stays on `2.1`; `Save` starts `Downloading`).

- **`filetypes`:** `("HTML report", "*.html")` (default), `("SpO2 file", "*.spo2")`, `("CSV", "*.csv")`, `("JSON", "*.json")` — labels omit `(*.ext)` because Tk appends it on Linux.
- **`initialdir`:** resolved from `FIEDLE400_WORKDIR` > saved setting > `.`; if the user saves into a different folder (and `FIEDLE400_WORKDIR` is not set), persist the new directory as the saved working folder.
- **`initialfile`:** pre-filled ISO filename (`<id>_<start_iso>_<end_iso>.html`, e.g. `user_2026-10-18T224107_2026-10-19T230540.html`) with `_1`/`_2` collision postfix applied upfront via `get_next_available_filename` (`P057`).
- **Overwrite & extension handling:** `confirmoverwrite=True`, plus `-typevariable` on Linux Tk so changing the `filetypes` filter updates the `.html`/`.spo2`/`.csv`/`.json` suffix when the user did not manually type an extension (re-confirming overwrite if the swapped path already exists).

### 2.3 Downloading

![Downloading (tkinter.ttk)](images/wizard-screen-downloading.png)

```text
+----------------------------------------------------------------------+
| Downloading…                                                         |
|                                                                      |
| Recording 2 of 2  (2026-10-19 23:05:40, duration 06:14:58)           |
| [██████████████████████░░░░]  83%                                    |
| Current: 13,950 / 22,498 records (62%) · Total: 42,283 / 50,831      |
|                                                                      |
|                                                            [Cancel]  |
+----------------------------------------------------------------------+
```

- Runs off the UI thread with a single overall progress bar and current/total recording and record counts (active recording index/start/duration, current and total record counts).
- `Cancel` saves any fully completed recordings and shows `Download failed` (`2.4`) with the partial path (or returns to `2.1` if zero finished).

### 2.4 Download Result

![Download completed (tkinter.Toplevel)](images/wizard-screen-download-completed.png)

```text
+------------------------------------------------------------+
| (i) Download completed                                     |
|     user_2026-10-18T224107_2026-10-19T230540.html          |
|                                                            |
|     [ ] Open HTML in browser                               |
|                                                            |
|                            [OK]                            |
+------------------------------------------------------------+
```

![Download failed (tkinter.messagebox)](images/wizard-screen-download-failed.png)

- **Download completed:** modal `tk.Toplevel` dialog (`::tk::icons::information`, or `::tk::icons::warning` with warning lines appended if `download_warnings` or `device_helpers.probe_out_alert` occurred) showing `Download completed`, the saved filename, and an `Open HTML in browser` checkbox (**unchecked by default**, shown when the saved file is `.html`; if checked on `OK`, opens the saved `.html` in the default browser); clicking `OK` returns to `2.1`.
- **Download failed:** `messagebox.showerror` showing the error reason (plus any partially saved path if earlier recordings were already written); clicking `OK` returns to `2.1`.

### 2.5 Delete Recordings

![Delete recordings (tkinter.messagebox)](images/wizard-screen-delete-confirm.png)

```text
+------------------------------------------------------------+
| Delete all recordings from the device?                     |
|                                                            |
| The device cannot delete individual recordings.            |
| All 2 stored recordings will be permanently removed.       |
|                                                            |
|                [Yes]          [No]                         |
+------------------------------------------------------------+
```

- Uses `messagebox.askyesno` (`icon="warning"`, `default="no"`).
- States that the device cannot delete individual recordings and all stored recordings will be permanently removed.
- On `Yes`, erase the device and re-list sessions (`WizardController.delete_all_recordings`), reporting honestly if any recording remains; on `No`, return to `2.1`.

### 2.6 Set Device Time

![Set device time (tkinter.messagebox)](images/wizard-screen-set-time.png)

```text
+--------------------------------------------------+
| Set device time                                  |
|                                                  |
| (?) Sync device clock to system time?            |
|                                                  |
|                 [OK]     [Cancel]                |
+--------------------------------------------------+
```

- Disabled on `PO-250` (`cms50f37`, RTC write unsupported per `T-105`).
- Uses `messagebox.askokcancel`; on `OK`, sends `0x83` with `datetime.now()` and waits for the `0xF3` ACK (showing `messagebox.showerror` only if the device fails or gives no `0xF3` reply); on `Cancel`, returns to `2.1`.

### 2.7 Set Device ID (`P146`)

![Set ID (tkinter.simpledialog)](images/wizard-screen-set-username.png)

```text
+------------------------------------------------------+
| Set ID                                               |
|                                                      |
| ID (1–7 chars: A–Z, a–z, 0–9, space, _, -, +):       |
| [user                                              ] |
|                                                      |
|                      [OK]   [Cancel]                 |
+------------------------------------------------------+
```

- Disabled on `PO-250`/`PO-300` (PO-400 only).
- Uses `tkinter.simpledialog.askstring`, pre-filled with the current Device ID.
- Validates `1–7 chars: A–Z, a–z, 0–9, space, _, -, +` (at least 1 non-space character) and writes the Device ID to the PO-400 via `0x8F 0x03`, verifying the `0xFF 0x00` ACK and `8E 03 11` read-back.
- On `OK`, updates `ID:` in `Device` (`2.1`) and passes the ID to saved exports and filenames; `Cancel` returns to `2.1` unchanged.

### 2.8 Convert SpO2 File to HTML

![Select SpO2 file (tkinter.filedialog)](images/wizard-screen-convert-open.png)

![Save HTML report (tkinter.filedialog)](images/wizard-screen-convert-save.png)

![Conversion completed (tkinter.Toplevel)](images/wizard-screen-convert-completed.png)

```text
+------------------------------------------------------------+
| Convert SpO2 file to HTML                                  |
|                                                            |
| (i) Conversion completed                                   |
|     user_2026-10-18T224107_2026-10-19T230540.html          |
|                                                            |
|     [ ] Open HTML in browser                               |
|                                                            |
|                            [OK]                            |
+------------------------------------------------------------+
```

- Opens `tkinter.filedialog.askopenfilename` (`filetypes=[("SpO2 file", "*.spo2 *.SpO2")]`, `initialdir` from `FIEDLE400_WORKDIR` > saved setting > `.`; `Cancel` returns to `2.1`).
- Loads input via `recording.load_session_file`, then opens `tkinter.filedialog.asksaveasfilename` (`filetypes=[("HTML report", "*.html")]`, `defaultextension=".html"`, `initialdir` = input file's folder, `initialfile` = `<stem>.html` pre-postfixed with `_1`/`_2` via `get_next_available_filename` if `<stem>.html` exists, `confirmoverwrite=True`; `Cancel` returns to `2.1`).
- Writes `spo2_viewer.build_viewer_html(records, device_id=...)` and shows a modal `tk.Toplevel` dialog (`Conversion completed`, saved filename, and `Open HTML in browser` checkbox **unchecked by default**; if checked on `OK`, opens the generated `.html` in the default browser), or `messagebox.showerror` (`Conversion failed` + error reason) on read/write error.

### 2.9 About

![About fiedle400 (tkinter.Toplevel)](images/wizard-screen-about.png)

```text
+--------------------------------------+
| About fiedle400                      |
|                                      |
| fiedle400 v0.6.3                     |
| github.com/psytrap/fiedle400 (link)  |
|                                      |
|                 [OK]                 |
+--------------------------------------+
```

- Opens a modal `tk.Toplevel` (`About fiedle400`) showing `fiedle400 v<__version__>` and a clickable blue underlined `github.com/psytrap/fiedle400` link (`webbrowser.open("https://github.com/psytrap/fiedle400")`).
- Closes on `OK`, `Enter`, `Esc`, or window close; any background hotplug scan that completes while the modal is open is deferred and applied on close.

### 2.10 Event Defaults

![Event defaults (tkinter.Toplevel)](images/wizard-screen-event-defaults.png)

```text
+-------------------------------------------------------------------+
| Event defaults                                                    |
| +- Desaturation event ------------------------------------------+ |
| | Fall of at least (1–20 %):                            [   4 ] | |
| | Minimum duration (1–180 s; max 180 s fixed):          [  10 ] | |
| | Severe if under (1–99 %):                             [  88 ] | |
| +---------------------------------------------------------------+ |
| +- Pulse-rate event --------------------------------------------+ |
| | Fall of at least (2–20 bpm):                          [   6 ] | |
| | Minimum duration (1–180 s; max 180 s fixed):          [   8 ] | |
| +---------------------------------------------------------------+ |
| [Reset defaults]                                [Save]   [Cancel] |
+-------------------------------------------------------------------+
```

- Always enabled on `2.1` (even when disconnected), since defaults are stored locally in `config.json`.
- Opens a modal `tk.Toplevel` (`Event defaults`) pre-filled with the active saved parameters (`config.get_event_parameters()`).
- **`Reset defaults`** populates all five inputs with factory defaults (`4%`, `10 s`, `88%`, `6 bpm`, `8 s`) so the user can review them before clicking **`Save`**.
- **`Save`** validates all five fields as integers within their allowed bounds (showing `messagebox.showerror` without closing on invalid input), persists them via `config.set_event_parameters(...)`, and closes the dialog; newly exported HTML reports (from `Download selected` or `Convert SpO2 file to HTML`) are computed and seeded with these defaults.
- **`Cancel`**, `Esc`, or window close discards unsaved edits; any background hotplug scan completing while the modal is open is deferred and applied on close.
