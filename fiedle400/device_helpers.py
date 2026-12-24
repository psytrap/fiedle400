"""Shared device metadata, erase-safety, and sentinel-alert helpers."""

from typing import List, Optional

from fiedle400 import protocol

PROJECT_URL = "https://github.com/psytrap/fiedle400"

ERASE_USB_ID = ("28E9", "028A")  # PO-400: the only device erase was ever tested on

ERASE_REFUSED = (
    "Erase is only enabled for the PO-400 (USB 28E9:028A). This device is "
    "download-only in fiedle400; erase its recordings on the device itself."
)


def erase_supported(device) -> bool:
    """Return True only when `device` is a PO-400 USB HID device (fails closed)."""
    if getattr(device, "backend_name", None) == "serial":
        return False
    try:
        meta = device.get_descriptor_info()
        vid, pid = meta.get("vid_hex"), meta.get("pid_hex")
    except Exception:
        return False
    if not isinstance(vid, str) or not isinstance(pid, str):
        return False
    return (vid.upper(), pid.upper()) == ERASE_USB_ID


def model_lines(device, model_string) -> List[str]:
    """Return human-readable model/transport line and optional untested-model warning."""
    try:
        meta = device.get_descriptor_info()
    except Exception:
        meta = {}
    vid, pid = meta.get("vid_hex"), meta.get("pid_hex")
    vid = vid if isinstance(vid, str) and vid else "?"
    pid = pid if isinstance(pid, str) and pid else "?"
    transport = "USB serial" if getattr(device, "backend_name", None) == "serial" else "USB HID"
    wire = getattr(device, "protocol", "po400")
    wire = wire if isinstance(wire, str) else "po400"
    lines = [f"{protocol.describe_model(model_string, wire)}  ({transport}, {vid}:{pid})"]
    if not protocol.is_known_model(model_string, wire):
        lines.append(
            "This model has not been tested with fiedle400 yet. Downloading should work but is "
            f"unconfirmed; please send the output of 'fiedle400 info' to {PROJECT_URL}/issues"
        )
    return lines


def probe_out_alert(records: List[dict]) -> Optional[str]:
    """Return a one-time alert if any record uses the storage-path probe-out sentinel.

    Only matches the literal string `"probe-out"` (RELEASE_PLAN.md T1 sentinel path),
    not legacy combined flag strings such as `"probe-out,searching,low-perfusion"`.
    """
    hits = sum(1 for record in records if record.get("flags") == "probe-out")
    if not hits:
        return None
    return (
        "\n" + "=" * 70 + "\n"
        "FINGER-OUT (PROBE-OUT) DETECTED IN DOWNLOADED DATA\n"
        + "=" * 70 + "\n"
        f"{hits} of {len(records)} record(s) show a finger-out reading via the "
        "storage-path sentinel (SpO2 127 / pulse 255). This specific code path "
        "(RELEASE_PLAN.md T1) has never been confirmed against real hardware "
        "before -- please open a bug report at "
        f"{PROJECT_URL}/issues with this download's "
        "saved file attached, so this can finally be verified.\n"
        + "=" * 70
    )
