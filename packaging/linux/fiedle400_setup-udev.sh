#!/bin/sh
# Installs the udev rules the PO-400 (VID 28e9, PID 028a) needs for non-root
# HID access on Linux, and optionally adds your user to the 'dialout' group
# for USB-serial models (PO-250, PO-300). Deliberately small and standalone --
# read it top to bottom before running it, since it must run as root.
#
# This script WRITES SYSTEM FILES. It does not:
#   - download or run anything else,
#   - touch any file outside /etc/udev/rules.d/ (except optional `usermod -aG
#     dialout <user>` if you confirm),
#   - modify the fiedle400 binary or its settings.
# If a rule file it would write already exists with DIFFERENT content (an
# older fiedle400 version, a manual edit, or an unrelated rule for this
# device), it asks before overwriting -- it never clobbers silently.
#
# Usage:
#   sudo ./fiedle400_setup-udev.sh
#
# fiedle400 itself (via `fiedle400 selftest`) only ever points you at this
# script; it never invokes sudo on its own.

set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "This script writes to /etc/udev/rules.d/, which needs root." >&2
    echo "Run it again as:" >&2
    echo "  sudo $0" >&2
    exit 1
fi

VID="28e9"
PID="028a"
RULES_DIR="${FIEDLE400_UDEV_RULES_DIR:-/etc/udev/rules.d}"
GROUP_FILE="${FIEDLE400_GROUP_FILE:-/etc/group}"

write_rule() {
    path="$RULES_DIR/$1"
    content="$2"
    if [ -f "$path" ]; then
        if [ "$(cat "$path")" = "$content" ]; then
            echo "Already up to date: $path"
            return
        fi
        echo "Existing rule differs: $path"
        echo "  current: $(cat "$path")"
        echo "  new:     $content"
        printf "Overwrite? [y/N]: "
        read -r ans || ans="n"
        case "$ans" in
            y|Y|yes|Yes) ;;
            *) echo "Skipped: $path (left unchanged -- the PO-400 may not work until this is resolved)"; return ;;
        esac
    fi
    printf '%s\n' "$content" > "$path"
    echo "Wrote: $path"
}

# hidraw: the primary access path fiedle400 uses on Linux (--backend hidraw).
# TAG+="uaccess" grants the active console session access via systemd-logind,
# so MODE="0666" below is a fallback, not the primary access mechanism.
write_rule "99-pulsox.rules" \
    "SUBSYSTEM==\"hidraw\", ATTRS{idVendor}==\"$VID\", ATTRS{idProduct}==\"$PID\", MODE=\"0666\", TAG+=\"uaccess\""

# usb: needed by the cross-platform `hid` backend (--backend hid), which on
# Linux goes through libusb rather than the hidraw node directly.
write_rule "99-pulsox-usb.rules" \
    "SUBSYSTEM==\"usb\", ATTR{idVendor}==\"$VID\", ATTR{idProduct}==\"$PID\", MODE=\"0666\", TAG+=\"uaccess\""

# tty: only relevant if the device ever enumerates as a serial device instead
# of HID (older firmware variants); harmless to install even if it never
# matches on this hardware.
write_rule "99-pulsox-serial.rules" \
    "SUBSYSTEM==\"tty\", ATTRS{idVendor}==\"$VID\", ATTRS{idProduct}==\"$PID\", MODE=\"0666\", GROUP=\"dialout\""

udevadm control --reload-rules
udevadm trigger

echo
setup_dialout() {
    if [ ! -f "$GROUP_FILE" ] || ! grep -q '^dialout:' "$GROUP_FILE"; then
        echo "Note: group 'dialout' not found in $GROUP_FILE; skipping USB-serial (PO-250 / PO-300) group setup."
        return
    fi

    TARGET_USER="${SUDO_USER:-}"
    if [ -z "$TARGET_USER" ] || [ "$TARGET_USER" = "root" ]; then
        TARGET_USER="$(logname 2>/dev/null || true)"
    fi

    if [ -z "$TARGET_USER" ] || [ "$TARGET_USER" = "root" ]; then
        echo "Note: could not determine a non-root user for USB-serial models (PO-250, PO-300)."
        echo "If you use a PO-250 or PO-300, run: sudo usermod -aG dialout <your-username>"
        return
    fi

    user_groups="$(id -nG "$TARGET_USER")"
    case " $user_groups " in
        *" dialout "*)
            echo "Already in 'dialout' group: $TARGET_USER (for USB-serial PO-250 / PO-300)"
            return
            ;;
    esac

    echo "USB-serial oximeters (PO-250, PO-300) need '$TARGET_USER' in the 'dialout' group"
    echo "(not needed for the PO-400, which uses USB HID above)."
    printf "Add '%s' to group 'dialout'? [Y/n]: " "$TARGET_USER"
    if read -r ans; then
        : "${ans:=y}"
    else
        ans="n"
    fi
    case "$ans" in
        y|Y|yes|Yes)
            usermod -aG dialout "$TARGET_USER"
            echo "Added '$TARGET_USER' to 'dialout'. Log out and back in for the change to take effect."
            ;;
        *)
            echo "Skipped 'dialout' group setup (USB-serial PO-250 / PO-300 access may be denied until added)."
            ;;
    esac
}

setup_dialout

echo
echo "Done. If the PO-400 is already plugged in, unplug and reconnect it once"
echo "so the new rule applies, then run: fiedle400 selftest"
