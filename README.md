# fiedle400

Desktop GUI and CLI tool for **Pulox PO-400**, **PO-250**, and **PO-300** pulse oximeters on **Windows, Linux, and macOS** (zero external dependencies on Linux — Python standard library only).

![fiedle400 GUI](docs/images/wizard-screen-device.png)

> **Status: beta.** Verified against real PO-400 (Windows and Linux) and PO-250 (Linux) hardware. See [docs/RELEASE_PLAN.md](docs/RELEASE_PLAN.md).

---

## Supported Devices

| Device | Connection | Status |
| :--- | :--- | :--- |
| **Pulox PO-400** | USB HID | Verified on real hardware (Windows & Linux) |
| **Pulox PO-250** | USB-serial | Verified on real hardware (Linux, read-only, no device clock) |
| **Pulox PO-300** | USB-serial | Untested on real hardware (simulated only, read-only) |
| **Contec CMS50\*** (`CMS50D+`, `CMS50E`, `CMS50F`, `CMS50I`, `CMS50H`) | Any | Untested and not supported ([docs/CMS50_COMPATIBILITY.md](docs/CMS50_COMPATIBILITY.md)) |

---

## Installation

### Windows

Download `fiedle400-setup.exe` from [GitHub Releases](https://github.com/psytrap/fiedle400/releases) and run it: installs per-user to `%LOCALAPPDATA%\Programs\fiedle400` with no admin rights required. Launch from the Start Menu (opens the GUI directly) or the Explorer right-click **Open fiedle400 here** entry. Verified on Windows 8.1 and newer with the stock HID class driver (no Zadig or manual driver step).

**From source (Windows):** requires Python 3.11+ and `pip install hidapi` (or `pip install hid`).

```cmd
fiedle400.bat --help
fiedle400.bat info
python -m fiedle400 info
```

### Linux

Requires Ubuntu 22.04 LTS or newer (glibc 2.35+). Download `fiedle400-linux-x64.tar.gz` from [GitHub Releases](https://github.com/psytrap/fiedle400/releases), then:

```bash
tar xzf fiedle400-linux-x64.tar.gz
./install.sh                     # installs to ~/.local/bin, no root needed
sudo ./fiedle400_setup-udev.sh   # one-time udev rules (and optional dialout group)
fiedle400 selftest               # read-only check: detect, connect, handshake, sessions
```

- `install.sh` installs `~/.local/bin/fiedle400` and a GUI desktop launcher (`Terminal=false`, working directory `~/Documents/fiedle400`) without root or `sudo`.
- `fiedle400_setup-udev.sh` installs `/etc/udev/rules.d/99-pulsox*.rules` for non-root HID access and optionally adds your user to `dialout` for USB-serial models (PO-250 / PO-300); log out and back in if added.

**From source (Linux):** zero external dependencies (Python standard library only):

```bash
python3 -m fiedle400            # GUI wizard
python3 -m fiedle400 info
sudo packaging/linux/fiedle400_setup-udev.sh
```

**Uninstall (Linux):**

- **Binary & launcher:** `./install.sh --uninstall` (removes `~/.local/bin/fiedle400` and `~/.local/share/applications/fiedle400.desktop`)
- **Saved settings:** prompted interactively by `./install.sh --uninstall` (`~/.config/fiedle400`, or `$XDG_CONFIG_HOME` if set)
- **udev rules:** `sudo rm -f /etc/udev/rules.d/99-pulsox*.rules && sudo udevadm control --reload-rules && sudo udevadm trigger`
- **`pip` / `pipx` install:** `pip uninstall fiedle400` or `pipx uninstall fiedle400`
- **Recordings:** never removed (launcher defaults to `~/Documents/fiedle400`)

### macOS

Apple Silicon builds (`fiedle400-macos-arm64`) are untested on real Mac hardware:

```bash
chmod +x fiedle400-macos-arm64
xattr -d com.apple.quarantine fiedle400-macos-arm64
./fiedle400-macos-arm64 --version
```

For USB-serial models on macOS, pass `--device /dev/cu.…`.

---

## Usage

Run `fiedle400` with no arguments to open the desktop GUI: monitor device connection, select and download recordings (`.html`, `.spo2`, `.csv`, `.json`) with an optional **Open HTML in browser** checkbox, convert `.spo2` files to `.html`, configure **Event defaults** for HTML analysis, set the PO-400 clock, read or set the PO-400 Device ID (**ID** / **Set ID**), and delete PO-400 recordings. See [docs/WIZARD_UI.md](docs/WIZARD_UI.md).

Saved `.html` files are self-contained interactive viewers with an editable **ID**, **Exclude** area selection (drag-to-exclude artifacts with live recalculation), a persistent **Comment** field, **Save as edited HTML**, **Save as Report**, and **Print**.

For scripting or headless use, run `fiedle400 --help` (and `fiedle400 <command> --help`, e.g. `fiedle400 set-id <ID>`, `fiedle400 config --device-id <ID>`, or `fiedle400 config --desat-drop 3 --desat-min-time 10 --desat-criteria 90 --pulse-drop 6 --pulse-min-time 8` / `--reset-event-defaults`). When `tkinter` or a display is unavailable, launching `fiedle400` prints that hint and exits `1`.

---

## Development & Testing

```bash
python3 -m unittest discover -s tests -t .                         # stdlib-only mock & simulator suite
.venv/bin/python -m ruff check fiedle400 tests scripts             # lint check (zero warnings)
.venv/bin/python -m mypy fiedle400                                 # type check (zero errors)
FIEDLE400_LIVE=1 .venv/bin/python -m unittest tests.test_device_live -v  # opt-in live PO-400 tests
```

For dev `.venv` setup (`python3 -m venv .venv && .venv/bin/python -m pip install -e ".[dev]"`), pre-flight gates, wire capture (`tests/capture_tools/record_exchange.py`), and platform troubleshooting, see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/RELEASE_PLAN.md](docs/RELEASE_PLAN.md).

---

## Documentation

- [docs/WIZARD_UI.md](docs/WIZARD_UI.md) — GUI wizard screen specification and screenshots
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Architecture, layer contracts, device/protocol matrix, and doc router
- [docs/PROTOCOL.md](docs/PROTOCOL.md) — PO-400 / PO-300 wire protocol (Protocol C)
- [docs/PROTOCOL_B.md](docs/PROTOCOL_B.md) — PO-250 wire protocol (Protocol B)
- [docs/SPO2_FORMAT.md](docs/SPO2_FORMAT.md) — Binary `.SpO2` file format specification
- [docs/CMS50_COMPATIBILITY.md](docs/CMS50_COMPATIBILITY.md) — Contec CMS50 compatibility matrix
- [docs/PACKAGING.md](docs/PACKAGING.md) — Building binaries, Windows installer, and Linux tarball
- [docs/RELEASE_PLAN.md](docs/RELEASE_PLAN.md) — Release gates, versioning, and open findings
- [AGENTS.md](AGENTS.md) — Contributor guardrails and repository conventions

---

## License & Support

Licensed under [THE BEER-WARE LICENSE (Revision 42)](LICENSE): retain the notice, do what you want with the code, and if it is useful to you, buy the author a beer or coffee.

Device support is limited by the physical oximeters available for testing (currently PO-400 and PO-250). Contributions toward additional Pulox / Contec hardware — or sharing real USB captures and test runs for untested models like the PO-300 — directly expand verified device coverage.
