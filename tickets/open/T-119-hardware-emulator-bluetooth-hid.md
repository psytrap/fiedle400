# T-119: Hardware emulator over Bluetooth and over USB HID

- **Priority:** Low
- **Owner:** Either (local: the boards; cloud: firmware and tests)
- **Related:** [T-108](T-108-po300-bluetooth-support.md) (PO-300 Bluetooth), [T-116](../done/2026-W45/T-116-emulator-erase-empties-storage.md) (emulator erase), [T-117](../done/2026-W45/T-117-long-preflight-hwsim-tests.md) (HID framing in the simulator)
- **Scope & Relevant Files:**
  - `hardware/serial-emulator/` (`emulator.h`, sketches, `host_sim.cpp`)
  - `hardware/serial-emulator/README.md`
  - `tests/test_serial_emulator.py`

---

## Description & Context

psytrap asked for this on 2026-11-05: "Another ticket hw-emulator for bluetooth and HID".

The Arduino emulator today is a USB-serial device: an Uno with its stock USB ID, picked with
`-d`. psytrap will not reflash the Uno's 16U2 (2026-11-04), so the Uno cannot be a HID device.

Wanted:
- **HID:** a board that enumerates as the PO-400 (`28E9:028A`, 64-byte reports) and runs the
  same `emulator.h`, so `fiedle400` finds it with no `-d`, through hidraw on Linux and `hid` on
  Windows and macOS. It needs native USB: an ATmega32U4 board (Leonardo, Pro Micro) or an
  RP2040/ESP32-S3 with TinyUSB. Its reports could carry the 0xFF fill of `hwsim.HidFramer`
  (T-117), or what [T-118](T-118-capture-long-po400-download.md) finds on the real device.
- **Bluetooth:** a Serial Port Profile device (a virtual COM port on the host, as Contec's
  protocol V7.0 describes, T-108): an HC-05/HC-06 module on the Uno's UART, or an ESP32 with
  classic Bluetooth. This gives the PO-300 Bluetooth path something to test against.
- `host_sim.cpp` keeps building the same code on the PC, so the tests run in the cloud.

Open questions for psytrap: which boards are at hand, and whether a USB ID of `28E9:028A` on a
hobby board is acceptable (it is Contec's ID, used only on the test bench).

---

## Criteria

- [ ] A HID emulator build that `fiedle400 sessions` and `download` find with no `-d` (Linux hidraw and `hid`)
- [ ] A Bluetooth emulator build that `fiedle400 download -d <rfcomm/COM port>` downloads from
- [ ] `hardware/serial-emulator/README.md` covers both builds
- [ ] Tests pass (`python3 -m unittest discover -s tests -t .`)
