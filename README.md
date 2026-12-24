# Pulsox PO-400 CLI Tool (`fiedle400`)

A lightweight Python Command-Line Interface (CLI) to communicate with the **Pulsox PO-400** (and compatible Contec CMS-50 series) pulse oximeter over USB HID. Runs on **Windows and Linux**, verified against real hardware on both (macOS support is present but not yet verified).

![Fiedle400 Downloader](docs/images/wizard-screen-device.png)

> **Status: beta.** Verified against real hardware, including a real finger-on-probe session with a plausible SpO2/heart-rate trace. See [RELEASE_PLAN.md](docs/RELEASE_PLAN.md).

For the code architecture see [ARCHITECTURE.md](docs/ARCHITECTURE.md); for the byte-level protocol see [PROTOCOL.md](docs/PROTOCOL.md).

---

## Features

**Get your data off the device -- the main reason this tool exists**
- **`fiedle400 download`**: extracts stored recordings and saves them, by default as a **self-contained HTML page** (`.html`: chart, desaturation and pulse-rate event report with adjustable parameters, print button; open it in any browser, now or later, no install), embedding the configured User #1 username. Default filenames match the GUI (`fiedle400_<start>_<end>.<ext>` on clocked devices, `fiedle400_download_<timestamp>.<ext>` on clockless devices such as the PO-250, with `_1`/`_2` collision postfixing). `-f spo2` (SpO2 Assistant / OSCAR), `-f csv` and `-f json` are still available; `-o name.spo2` (or any `.html`/`.csv`/`.json`) also picks the format by extension. The command never opens a browser. Non-destructive: device memory is untouched unless you separately choose to clear it. `Ctrl+C` aborts cleanly without writing a partial file (exit `130`).
- **`fiedle400 view [FILE]`**: shows a `.spo2`/`.csv`/`.json` recording already on disk in the HTML viewer, without leaving a file behind (a temporary page is opened in your default browser and removed). Without FILE it takes the latest recording in the current directory, then in the working directory.
- **`fiedle400 convert [FILE] [-o OUT]`**: converts a `.spo2`/`.csv`/`.json` recording on disk to a standalone HTML report (`<recording>.html` next to the recording, or `OUT`), embedding the configured User #1 username, without opening a browser. Standard library only.
- **Interactive GUI wizard (`fiedle400`, no arguments)**: opens the `tkinter` GUI to inspect device status, download recordings, convert `.spo2` recordings to `.html`, set the device clock, set a local User #1 username, and manage device memory. It saves into the working directory (same precedence as `download`, below). When `tkinter` or a display is unavailable, it prints a hint to run `fiedle400 --help` for the CLI subcommands and exits `1`. `--help` shows the project page.

**Driver**
- **Dual-backend**: Linux defaults to `hidraw` -- 100% standard library, zero external dependencies (`pip install` is NOT required). Windows and macOS default to `hid` (`import hid`, pulled in automatically on those platforms). Pass `--backend hid` on Linux to develop and test the cross-platform path locally.
- **USB-serial models (untested, T-101)**: a `serial` backend for Contec oximeters that connect as a serial port instead of HID, standard library only, including the PO-250's own protocol (**experimental**, T-105). See [Other models](#other-models-po-250-experimental-po-300-untested).

**Everyday use**
- **`fiedle400 selftest`**: a one-command, read-only hardware check (detection, connect, handshake, clock, sessions) against the real device -- no env var needed, unlike the test suite's opt-in live tests; running this command is itself the signal that a check is wanted. Automatically probes every backend this platform supports (e.g. both `hidraw` and `hid` on Linux) in one run; only the primary backend's result affects the exit code, so a known-flaky secondary backend never masks an otherwise-healthy device.
- **`fiedle400 info`**: auto-detects the connected oximeter (the PO-400 is `VID 0x28E9`, `PID 0x028A`; other models see below), names the model from the device's own model string, and reports its hardware model, firmware version, serial number, user profile, and storage geometry -- printing "not reported by the device" rather than guessing at whatever it doesn't actually answer (most likely a device firmware limitation, not something more reverse-engineering would fix -- see `PROTOCOL.md` §3.3).
- **`fiedle400 sessions`**: lists every recorded session in device memory from the stored index table. A session recorded in the PO-400's Manual mode (as opposed to its default Auto/flash-storage mode) is tagged `(Manual mode)`; `download` picks it up automatically, no separate flag needed.
- **`fiedle400 clear`**: deletes stored sessions from device flash memory -- the only destructive command, confirmed by default. Erases Auto-mode and Manual-mode recordings alike; either way, it re-checks the device afterward and reports if a recording is still listed instead of claiming success blindly. `-s N` is kept for future/experimental single-session erasure (not currently supported by PO-400 Auto-mode firmware, `T-074`).

**Clock**
- **`fiedle400 set-time [TIMESTAMP]`**: sends the clock set (`0x83`) command, defaulting to the current system time when no `'YYYY-MM-DD HH:MM:SS'` timestamp is given (`set-time` is unverified against real hardware and refused on the clockless PO-250). Stored sessions on clocked devices carry their own timestamps regardless; `info` and `selftest` still probe `0x82` read-only.

**Other**
- **`fiedle400 config`**: shows or changes where recordings are saved (`--workdir`) and the local User #1 username (`--username`, persisted in `config.json`; empty resets to `"user"`).

---

## Running on Windows

### 1. Install the standalone binary

Download `fiedle400-setup.exe` from the [GitHub Release](https://github.com/psytrap/fiedle400/releases) and run it --
no admin rights needed, installs per-user to `%LOCALAPPDATA%\Programs\fiedle400`.
Launch it from the Start Menu entry (opens the interactive wizard directly;
there is no console to type into) or the Explorer right-click "Open fiedle400
here" entry. Verified on Windows 8.1 and newer with a real device attached.

Device access needs no setup on Windows: the PO-400 binds to the stock HID
class driver automatically (no Zadig, no manual driver step).

#### Running from source instead

- Python 3.11+
- `hid` library: `pip install hid` (CI and the release binary use the `hidapi` package, which also provides `import hid`)

```cmd
REM Windows batch wrapper
fiedle400.bat --help
fiedle400.bat info

REM Or via the Python module directly
python -m fiedle400 --help
python -m fiedle400 info
```

---

## Running on Linux

### 1. Install the standalone binary

The binary needs Ubuntu 22.04 LTS or newer (or another distribution with glibc 2.35 or newer).

Download `fiedle400-linux-x64.tar.gz` from the [GitHub Release](https://github.com/psytrap/fiedle400/releases), then:

```bash
tar xzf fiedle400-linux-x64.tar.gz
./install.sh            # installs to ~/.local/bin, no root needed
sudo ./fiedle400_setup-udev.sh   # one-time device-access setup, needs root
fiedle400 selftest      # verify: detection, connect, handshake, RTC, sessions
```

`install.sh` never touches anything outside your home directory and never
invokes `sudo` itself. `fiedle400_setup-udev.sh` is the opposite -- small,
standalone, and dedicated to writing the udev rules the PO-400 needs for
non-root HID access (and offering `[Y/n]` to add your user to `dialout` for
USB-serial `PO-250` / `PO-300` models), worth reading top to bottom before
running it as root (see `packaging/linux/`). `fiedle400 selftest` likewise never
invokes `sudo`; if it reports the device as "found but not readable/writable",
it names that script as the fix rather than trying to elevate on its own.

#### Uninstall on Linux

| What | How to remove it |
|---|---|
| Standalone binary and desktop launcher | `./install.sh --uninstall` (from the extracted release folder). Removes `~/.local/bin/fiedle400` and `~/.local/share/applications/fiedle400.desktop`. |
| Saved settings | The same command asks, for each, before removing `~/.config/fiedle400/` (and `~/.config/po400/`, if you used the tool before it was renamed). Default is to keep them. Without the script: `rm -rf ~/.config/fiedle400 ~/.config/po400`. |
| Device-access (udev) rules | Needs root, so the script only prints it: `sudo rm -f /etc/udev/rules.d/99-pulsox*.rules && sudo udevadm control --reload-rules && sudo udevadm trigger` |
| Installed with pip or pipx | `pip uninstall fiedle400` or `pipx uninstall fiedle400`. Settings and udev rules as above. |
| Recordings | Never removed. They are in your working folder (`fiedle400 config` shows it; the launcher uses `~/Documents/fiedle400`). |

(`$XDG_CONFIG_HOME` replaces `~/.config` in the settings paths if you set it.)

#### Running from source instead

No external libraries or `pip install` required for the default `hidraw`
backend:
```bash
python3 -m fiedle400            # interactive wizard
python3 -m fiedle400 info
python3 -m fiedle400 sessions
python3 -m fiedle400 download -o recording.csv
```
Device access still needs the udev rules above -- run
`packaging/linux/fiedle400_setup-udev.sh` from a checkout the same way.

#### The `hid` (libusb) backend, for cross-platform testing on Linux

`--backend hid` is only needed if you are developing the cross-platform driver
itself; `hidraw` (the default) is what real Linux users should use.
`fiedle400_setup-udev.sh` installs both rules, so nothing extra is needed to
try it -- but be aware it is known to be unreliable on at least one Linux
machine (RELEASE_PLAN.md, finding T8): it connects, but the unlock handshake
and session query can get no useful reply where `hidraw` works perfectly
against the same device. Confirmed not to be a timing issue (polled a full
second with no change); root cause not yet found.

If you do try it: the installed `hid` module's backend matters. When it is
built against **libusb** rather than hidraw, it opens the raw USB node
(`/dev/bus/usb/...`) instead of `/dev/hidraw*`, and it **detaches the kernel
`usbhid` driver** while it holds the device, so `/dev/hidraw*` disappears for
the duration and takes a few tens of milliseconds to reappear after close.
Code that switches from `hid` to `hidraw` must wait for the node to return;
see `wait_for_hidraw_reattach()` in `tests/test_device_live.py`. To check which
backend your `hid` module uses, look at the path it reports -- `/dev/hidraw*`
means hidraw, a bus path like `1-7.4.4:1.0` means libusb:
```bash
python3 -c "import hid; print(hid.enumerate(0x28E9, 0x028A)[0]['path'])"
```

---

## Running on macOS

Untested on real Mac hardware; CI checks these exact steps on every release build (T-049).

1. Download `fiedle400-macos-arm64` (Apple Silicon) from the release page.
2. The binary is not signed, and a browser download is quarantined and loses its execute bit:
   ```bash
   chmod +x fiedle400-macos-arm64
   xattr -d com.apple.quarantine fiedle400-macos-arm64
   ./fiedle400-macos-arm64 --version
   ```

---

## Driver Backend Selection

You can explicitly choose the driver backend via the `--backend` (`--driver`) flag:

| Backend | Description | Default On | Dependencies |
|---|---|---|---|
| `hidraw` | Linux kernel direct `/dev/hidraw*` interface | **Linux** | Standard Library only (0 dependencies) |
| `hid` | Cross-platform driver via `import hid` | **Windows, macOS** | `pip install hid` |
| `serial` | USB-serial port (115200 baud) for Contec models that are not HID | used automatically when no HID device is found, or when `--device` names a serial port | Standard Library only |

```bash
# Force hidraw (Linux default):
fiedle400 --backend hidraw info

# Force hid (Windows default, or for testing on Linux):
fiedle400 --backend hid info

# A USB-serial model on a given port:
fiedle400 --device /dev/ttyUSB0 sessions      # Windows: --device COM3
```

### Other models (PO-250 experimental, PO-300 untested)

Nobody on the project owns a PO-250 or PO-300, so support for them is built from SpO2
Assistant's own code and only tested against a simulated device (T-101, T-104; `PROTOCOL.md` §5):

- `fiedle400` looks for every USB ID SpO2 Assistant scans: HID `28E9:028A` (PO-400) and
  `0483:5751`; USB-serial `10C4:EA60`, `1CBE:0002`, `0483:5740` (Linux and Windows find these
  by themselves; on macOS pass `--device /dev/cu.…`).
- Before a serial port (or the generic HID ID `0483:5751`) is used, fiedle400 sends the two
  read-only commands `info` starts with (unlock, model query) and uses the port only if it
  answers like an oximeter within 0.3 s; other devices on those USB IDs (ESP32/Arduino boards,
  STM32 adapters) are skipped. With several answering ports the first is used and the others
  named; `--device` picks one.
- The model is read from the device itself. A model fiedle400 has not been tested with is shown
  with its raw model string and a request to send the `info` output to the project.
- `sessions` and `download` work on these models; **`clear` and the wizard's erase are only
  enabled for the PO-400** (USB `28E9:028A`). Erase recordings on the device itself.
- On Linux a serial port needs your user in the `dialout` group (`sudo ./fiedle400_setup-udev.sh`
  offers this with `[Y/n]`, or run `sudo usermod -aG dialout $USER`; then log out and in again).

- **PO-250: download support is experimental (T-105, T-109).** `fiedle400` itself has never
  talked to a real PO-250 -- this is built from Contec's own protocol spec, a third-party
  open-source tool written against a real PO-250 (kaivol/pulox), and a 2014 download capture of a
  *different* device in the same protocol family (a CMS50F, not a PO-250). The PO-250 speaks
  Contec's other serial protocol ("protocol B", [`PROTOCOL_B.md`](docs/PROTOCOL_B.md)); if a
  serial port does not answer the PO-400's commands, `fiedle400` tries protocol B's read-only
  hello and uses the device as a PO-250 for `info`, `sessions` and `download`. Clock, live mode
  and erase are not supported on it. Treat this more cautiously than the PO-300 below: it has not
  even been tried against the real model's own replies yet, only a close relative's.

If you own one of these models, please run `fiedle400 info` and `fiedle400 sessions` and send
the output (T-102, T-109).

Contec's CMS50 oximeters (CMS50D+, CMS50E, CMS50F, CMS50I, CMS50H), the ones OSCAR reads, are
**not supported** (fiedle400 supports the PO-400, PO-250 and PO-300 only): a device that names
itself CMS50… is refused by name, even though the newer ones speak the PO-250's protocol. See [`CMS50_COMPATIBILITY.md`](docs/CMS50_COMPATIBILITY.md)
for the compatibility matrix.

---

## Usage Examples

```bash
# 1. Read device information
fiedle400 info

# 2. Synchronize device Real-Time Clock (RTC) to current system time (or explicit timestamp)
fiedle400 set-time

# 3. List all stored recording sessions
fiedle400 sessions

# 4. Download all sessions (default: an HTML viewer page you can open later)
fiedle400 download                            # fiedle400_<start>_<end>.html (or fiedle400_download_<timestamp>.html on PO-250)
fiedle400 download -f spo2 -o all_sessions.spo2   # Contec .SpO2 binary (SpO2 Assistant / OSCAR)

# 4b. Choose where recordings go and set local User #1 username
fiedle400 config --workdir ~/Recordings          # stored setting (asked once on first interactive run)
fiedle400 config --username alice                # local User #1 username in config.json (empty resets to "user")
fiedle400 download --workdir /tmp/run1           # this run only, not saved
FIEDLE400_WORKDIR=/tmp/run1 fiedle400 download       # same, for scripts and CI
# Precedence: -o > --workdir > FIEDLE400_WORKDIR > stored setting > current directory
# The GUI wizard (fiedle400 with no command) saves there too: FIEDLE400_WORKDIR > stored setting > current directory
# -d/-b/-v work before or after the command: fiedle400 -d /dev/hidraw3 sessions

# 5. Download a specific session to CSV or JSON
fiedle400 download -s 1 -o session_1.csv -f csv
fiedle400 download -s 1 -o session_1.json -f json

# 6. Look at or convert a recording that is already on disk
fiedle400 view                           # latest recording in the current directory (then the working directory)
fiedle400 view session_1.spo2            # explicit file (.spo2, .csv, or .json); opens a temporary page
fiedle400 convert session_1.spo2         # write session_1.html next to it instead, open nothing

# 7. Format / delete stored recording sessions from device flash memory
fiedle400 clear -y
```

---

## Running Unit Tests

Run the complete test suite (all tests use mocks and require 0 external dependencies):
```bash
python3 -m unittest discover -s tests -t .
```
The suite must give the same result on any machine: it does not touch real hardware, the real
`/dev` or `/sys`, your saved settings, or `FIEDLE400_*` variables.

The hardware tests in `tests/test_device_live.py` are opt-in, so the default run gives
the same result whether or not a device is attached. With a PO-400 plugged in:
```bash
FIEDLE400_LIVE=1 python3 -m unittest tests.test_device_live -v
```
With `FIEDLE400_LIVE=1` and no reachable device, the suite fails instead of skipping.
Concurrent live runs are serialised through a lock file (`fiedle400-live-tests.lock` in the
temp directory), because two processes opening the oximeter at once collide.

### Simulated hardware (Linux)

`tests/test_hwsim_linux.py` runs the real hidraw backend, sysfs scan, engine, detector, export and
CLI against a simulated PO-400 (`tests/hwsim.py`) that replays device bytes recorded in
`analysis/bum400_20260906_100516.pcap`. It needs no device and runs in the normal suite. Commands
the recording does not cover get no reply, and destructive commands are refused and logged.
`tests/test_hwsim_realtrace.py` does the same with a recording of the CLI's own traffic on a real
device (`tests/fixtures/cli-exchange.trace.json`), where every command the CLI sends has a recorded
answer. To
extend the recording with the CLI's own traffic from a real device (read-only; it contains the
recorded measurements, so review it before sharing):
```bash
python3 tests/capture_tools/record_exchange.py -o cli-exchange.trace.json          # info, sessions, download
python3 tests/capture_tools/record_exchange.py --no-download -o info.trace.json    # no measurements
# open questions (read-only): firmware query 80 00, and SpO2 reads at other sample offsets
python3 tests/capture_tools/record_exchange.py --no-download --probe-firmware --probe-offsets 0,1,2,50,107,214,215,300 -o probe.trace.json
```

---

## Documentation & Protocol References

- **[SPO2_FORMAT.md](docs/SPO2_FORMAT.md)**: Full binary format specification for Contec / Pulsox `.SpO2` files.
- **[ARCHITECTURE.md](docs/ARCHITECTURE.md)**: Code architecture, layer contracts, device/protocol matrix, doc router.
- **[AGENTS.md](AGENTS.md)**: Rules for contributors, human or AI: commands, invariants, delivery.
- **[PROTOCOL.md](docs/PROTOCOL.md)**: Bit-accurate protocol specification and packet byte maps.
- **[PACKAGING.md](docs/PACKAGING.md)**: How the binaries, the Windows installer and the Linux tarball are built.
- **[RELEASE_PLAN.md](docs/RELEASE_PLAN.md)**: Release gates, version-bump strategy, open findings.
