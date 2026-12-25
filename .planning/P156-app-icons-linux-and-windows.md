# P156: Add proper application icons on Linux and Windows

## Scope
- **Goal:** Give `fiedle400` a dedicated application icon across all Linux and Windows surfaces — Tk window titlebar/taskbar (including modals), Linux desktop launcher (`install.sh` + GNOME/KDE dock matching via `StartupWMClass`), Windows PE binary (`fiedle400.exe`), Inno Setup installer (`fiedle400-setup.exe`), Start Menu shortcuts, Explorer context menu, and Add/Remove Programs — with zero new runtime dependencies.
- **Non-Goals:**
  - No macOS `.app` bundle / `.icns` packaging changes (macOS stays single CLI/GUI binary).
  - No third-party runtime image libraries (Pillow stays out of runtime deps; Tk `PhotoImage` reads PNG natively on Tk 8.6+).
- **Files:**
  - `fiedle400/assets/fiedle400.png` (256×256 PNG) & `fiedle400/assets/fiedle400.ico` (multi-size 16/32/48/64/128/256 ICO) *(plus optional SVG source)*
  - `fiedle400/wizard_gui.py`
  - `fiedle400.spec`
  - `pyproject.toml`
  - `packaging/linux/install.sh`
  - `packaging/windows/fiedle400.iss`
  - `.github/workflows/build-release.yml`
  - `tests/test_wizard_gui.py`, `tests/test_packaging.py` *(or existing packaging test file)*
  - `docs/PACKAGING.md`

## Steps
1. **Design & commit canonical icon assets:**
   - Create a crisp, recognizable pulse-oximeter / SpO2 waveform icon in `fiedle400/assets/fiedle400.png` (256×256) and `fiedle400/assets/fiedle400.ico` (multi-resolution 16, 32, 48, 64, 128, 256 px) — review visually with the user before wiring.
   - Include `assets/*.png` and `assets/*.ico` in `pyproject.toml` `[tool.setuptools.package-data]` and `fiedle400.spec` `datas`.
2. **Tkinter runtime window & modal icons (`fiedle400/wizard_gui.py`):**
   - Pass `className="Fiedle400"` to `tkinter.Tk(className="Fiedle400")` on Linux so window managers match `StartupWMClass=Fiedle400`.
   - Add `_configure_window_icon(root, tkinter_module)` called from `run_wizard_gui()`:
     - Load `fiedle400/assets/fiedle400.png` via `tk.PhotoImage` and call `root.iconphoto(True, icon)` (storing a reference on `root` to prevent GC; `True` applies automatically to `About`, `Event defaults`, and completion modals).
     - On Windows (`sys.platform == "win32"`), also call `root.iconbitmap(default=ico_path)` for crisp 16×16/32×32 titlebar and taskbar rendering.
     - Fail silently on missing asset or `TclError`.
3. **Linux desktop launcher & release tarball (`packaging/linux/install.sh`, `.github/workflows/build-release.yml`):**
   - Include `fiedle400.png` in `fiedle400-linux-x64.tar.gz` in `.github/workflows/build-release.yml`.
   - Update `packaging/linux/install.sh` to install `fiedle400.png` to `~/.local/share/icons/hicolor/256x256/apps/fiedle400.png` (falling back cleanly if absent), set `Icon=fiedle400` and `StartupWMClass=Fiedle400` in `~/.local/share/applications/fiedle400.desktop`, run `gtk-update-icon-cache` if available, and remove the installed icon on `--uninstall`.
4. **Windows EXE & Inno Setup installer (`fiedle400.spec`, `packaging/windows/fiedle400.iss`):**
   - Pass `icon="fiedle400/assets/fiedle400.ico"` to `EXE(...)` in `fiedle400.spec` (when building on Windows) so `fiedle400.exe`, Start Menu shortcuts, and Explorer context menu `"Open fiedle400 here"` automatically display the app icon.
   - Set `SetupIconFile=..\..\fiedle400\assets\fiedle400.ico` and `UninstallDisplayIcon={app}\fiedle400.exe` in `packaging/windows/fiedle400.iss`.
5. **Tests & docs:**
   - Add unit tests verifying bundled icon assets exist, `_configure_window_icon()` sets `iconphoto`/`iconbitmap` and degrades silently on error, `install.sh` installs/removes the icon, and `fiedle400.spec` / `fiedle400.iss` reference the icon.
   - Update `docs/PACKAGING.md` to document the bundled icon and Linux hicolor icon install path.

## Verification
- `python3 -m unittest discover -s tests -t .`
- `DISPLAY=:0 python3 -m unittest tests.test_wizard tests.test_wizard_gui tests.test_wizard_gui_mockup -v`
- `.venv/bin/python -m ruff check fiedle400 tests scripts && .venv/bin/python -m mypy fiedle400`
- Visual check on Linux desktop (launcher + taskbar + titlebar) and Windows (`fiedle400-setup.exe`, Start Menu, Explorer context menu, window titlebar/taskbar).
