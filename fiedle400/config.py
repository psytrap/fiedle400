"""Persisted user settings for fiedle400.

Stores the working directory -- where recordings are saved -- in a small JSON
file in the platform's conventional settings location:

    Windows        %APPDATA%\\fiedle400\\config.json
    Linux / macOS  $XDG_CONFIG_HOME/fiedle400/config.json  ($XDG_CONFIG_HOME
                   defaults to ~/.config)

Only the *path* lives there, never the recordings themselves: the settings
directory is hidden on Windows, so data written into it would be effectively
invisible to the user.

The settings directory is deliberately separate from the install directory, so
uninstalling the program does not discard the preference, and reinstalling does
not reset it.

The tool used to be called po400. Settings saved under that name are copied to
the new location the first time they are read (the old file is left in place),
and the old PO400_* environment variables are still honoured when the
FIEDLE400_* ones are unset.
"""

import json
import os
import sys
from collections.abc import Mapping
from typing import Any

from . import desaturation

APP_NAME = "fiedle400"
LEGACY_APP_NAME = "po400"
ENVIRONMENT_PREFIX = "FIEDLE400_"
LEGACY_ENVIRONMENT_PREFIX = "PO400_"
CONFIG_FILENAME = "config.json"
WORKDIR_KEY = "workdir"
WORKDIR_ENVIRONMENT = "FIEDLE400_WORKDIR"
DEVICE_ID_KEY = "device_id"
LEGACY_USERNAME_KEY = "username"
DEFAULT_DEVICE_ID = "user"
EVENT_PARAMETERS_KEY = "event_parameters"

DESAT_DROP_MIN = 1
DESAT_DROP_MAX = 20
DESAT_MIN_TIME_MIN = 1
DESAT_MIN_TIME_MAX = desaturation.MAX_TIME
DESAT_CRITERIA_MIN = 1
DESAT_CRITERIA_MAX = 99
PULSE_DROP_MIN = 2
PULSE_DROP_MAX = 20
PULSE_MIN_TIME_MIN = 1
PULSE_MIN_TIME_MAX = desaturation.MAX_TIME

EVENT_PARAMETER_SPECS: dict[str, tuple[int, int, int, str]] = {
    "desat_drop": (desaturation.DROP, DESAT_DROP_MIN, DESAT_DROP_MAX, "Desaturation drop (%)"),
    "desat_min_time": (
        desaturation.MIN_TIME,
        DESAT_MIN_TIME_MIN,
        DESAT_MIN_TIME_MAX,
        "Desaturation minimum duration (s)",
    ),
    "desat_criteria": (
        desaturation.CRITERIA,
        DESAT_CRITERIA_MIN,
        DESAT_CRITERIA_MAX,
        "Desaturation severe threshold (%)",
    ),
    "pulse_drop": (desaturation.PULSE_DROP, PULSE_DROP_MIN, PULSE_DROP_MAX, "Pulse-rate drop (bpm)"),
    "pulse_min_time": (
        desaturation.PULSE_MIN_TIME,
        PULSE_MIN_TIME_MIN,
        PULSE_MIN_TIME_MAX,
        "Pulse-rate minimum duration (s)",
    ),
}

DEFAULT_EVENT_PARAMETERS: dict[str, int] = {
    key: spec[0] for key, spec in EVENT_PARAMETER_SPECS.items()
}


class WorkdirError(ValueError):
    """An explicitly requested working directory cannot be created or written to."""


def getenv(name: str, default: str = "") -> str:
    """Read a FIEDLE400_* variable, falling back to its pre-rename PO400_* name."""
    found = environment_source(name)
    return os.environ[found] if found else default


def environment_source(name: str) -> str | None:
    """Return which variable actually supplies `name` (new or legacy), or None."""
    if name in os.environ:
        return name
    if name.startswith(ENVIRONMENT_PREFIX):
        legacy = LEGACY_ENVIRONMENT_PREFIX + name[len(ENVIRONMENT_PREFIX):]
        if legacy in os.environ:
            return legacy
    return None


def _settings_base() -> str:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.join(
            os.path.expanduser("~"), "AppData", "Roaming"
        )
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
            os.path.expanduser("~"), ".config"
        )
    return base


def config_directory() -> str:
    """Return the directory holding the settings file (not created by this call)."""
    return os.path.join(_settings_base(), APP_NAME)


def legacy_config_path() -> str:
    """Where po400 (the pre-rename tool) kept its settings file."""
    return os.path.join(_settings_base(), LEGACY_APP_NAME, CONFIG_FILENAME)


def migrate_legacy_config() -> bool:
    """Copy a po400 settings file to the fiedle400 location if only the old one exists.

    Returns True when a file was copied. The old file is kept, so an older
    po400 install on the same machine keeps working. Any failure is silent:
    the user is simply asked for the working directory again.
    """
    new, old = config_path(), legacy_config_path()
    if os.path.exists(new) or not os.path.isfile(old):
        return False
    try:
        with open(old, encoding="utf-8") as file:
            content = file.read()
        os.makedirs(os.path.dirname(new), exist_ok=True)
        with open(new, "w", encoding="utf-8") as file:
            file.write(content)
        return True
    except OSError:
        return False


def config_path() -> str:
    """Return the full path of the settings file."""
    return os.path.join(config_directory(), CONFIG_FILENAME)


def default_workdir() -> str:
    """The location offered to the user when nothing is configured yet.

    On Windows this matches the Start Menu shortcut's working directory, so the
    icon and the saved setting agree. Elsewhere the current directory is the
    conventional CLI behaviour and stays the default.
    """
    if sys.platform == "win32":
        return os.path.join(os.path.expanduser("~"), "Documents", "fiedle400")
    return os.getcwd()


def load_config() -> dict:
    """Read the settings file. A missing or unreadable file yields {}."""
    migrate_legacy_config()
    try:
        with open(config_path(), encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_config(data: dict) -> str | None:
    """Write the settings file, creating its directory. Returns the path, or None on failure."""
    path = config_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as file:
            json.dump(data, file, indent=2)
            file.write("\n")
        return path
    except OSError:
        return None  # A read-only or unwritable home must not break the command


def get_workdir() -> str | None:
    """Return the configured working directory, or None when unset."""
    value = load_config().get(WORKDIR_KEY)
    return value if isinstance(value, str) and value.strip() else None


def set_workdir(path: str) -> str | None:
    """Store the working directory, preserving any other settings."""
    data = load_config()
    data[WORKDIR_KEY] = path
    return save_config(data)


def get_device_id() -> str:
    """Return the configured fallback Device ID, falling back to legacy 'username' or DEFAULT_DEVICE_ID."""
    data = load_config()
    for key in (DEVICE_ID_KEY, LEGACY_USERNAME_KEY):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return DEFAULT_DEVICE_ID


def set_device_id(device_id: str | None) -> str | None:
    """Store the fallback Device ID (resetting blanks to DEFAULT_DEVICE_ID), preserving other settings."""
    data = load_config()
    data[DEVICE_ID_KEY] = (device_id or "").strip() or DEFAULT_DEVICE_ID
    data.pop(LEGACY_USERNAME_KEY, None)
    return save_config(data)


def validate_event_parameters(parameters: Mapping[str, Any]) -> dict[str, int]:
    """Validate event-detection parameters against viewer/detector bounds.

    Missing or None fields fall back to factory defaults (`DEFAULT_EVENT_PARAMETERS`).
    Raises ValueError on unknown keys, non-integers, or out-of-range values.
    """
    unknown_keys = [key for key in parameters if key not in EVENT_PARAMETER_SPECS]
    if unknown_keys:
        raise ValueError(f"Unknown event parameter(s): {', '.join(sorted(unknown_keys))}.")

    validated: dict[str, int] = {}
    for key, (default_value, minimum, maximum, label) in EVENT_PARAMETER_SPECS.items():
        raw_value = parameters.get(key)
        if raw_value is None:
            validated[key] = default_value
            continue
        if not isinstance(raw_value, int) or isinstance(raw_value, bool):
            raise ValueError(f"{label} must be an integer between {minimum} and {maximum}.")
        if not (minimum <= raw_value <= maximum):
            raise ValueError(f"{label} must be between {minimum} and {maximum} (got {raw_value}).")
        validated[key] = raw_value
    return validated


def get_event_parameters() -> dict[str, int]:
    """Return configured default event-detection parameters, with per-field fallback to factory defaults."""
    stored = load_config().get(EVENT_PARAMETERS_KEY)
    resolved = dict(DEFAULT_EVENT_PARAMETERS)
    if not isinstance(stored, dict):
        return resolved
    for key, (_default_value, minimum, maximum, _label) in EVENT_PARAMETER_SPECS.items():
        raw_value = stored.get(key)
        if isinstance(raw_value, int) and not isinstance(raw_value, bool) and minimum <= raw_value <= maximum:
            resolved[key] = raw_value
    return resolved


def set_event_parameters(**overrides: int | None) -> dict[str, int]:
    """Merge validated event-parameter overrides with saved values and persist to config.json."""
    unknown_keys = [key for key in overrides if key not in EVENT_PARAMETER_SPECS]
    if unknown_keys:
        raise ValueError(f"Unknown event parameter(s): {', '.join(sorted(unknown_keys))}.")

    merged: dict[str, Any] = dict(get_event_parameters())
    for key, value in overrides.items():
        if value is not None:
            merged[key] = value
    validated = validate_event_parameters(merged)

    data = load_config()
    data[EVENT_PARAMETERS_KEY] = dict(validated)
    if save_config(data) is None:
        raise OSError(f"Could not write the settings file at {config_path()}")
    return validated


def reset_event_parameters() -> dict[str, int]:
    """Remove saved event-parameter overrides from config.json and return factory defaults."""
    data = load_config()
    if EVENT_PARAMETERS_KEY in data:
        data.pop(EVENT_PARAMETERS_KEY, None)
        if save_config(data) is None:
            raise OSError(f"Could not write the settings file at {config_path()}")
    return dict(DEFAULT_EVENT_PARAMETERS)


def ensure_usable_directory(path: str) -> str | None:
    """Create the directory if needed and confirm it is writable.

    Returns the absolute path, or None when it cannot be created or written to.
    """
    path = os.path.abspath(os.path.expanduser(path.strip().strip('"')))
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        return None
    if not os.path.isdir(path) or not os.access(path, os.W_OK):
        return None
    return path


def explicit_workdir(flag_value: str | None = None) -> str | None:
    """Return a per-run working directory from the --workdir flag or FIEDLE400_WORKDIR.

    The flag beats the environment variable. Neither is saved to the settings
    file and neither prompts, so scripts and CI can choose a location without
    side effects. Returns None when neither is given, so the caller falls back
    to resolve_workdir(). An explicit choice that is unusable raises
    WorkdirError instead of silently writing somewhere else.
    """
    source: str | None
    if flag_value and flag_value.strip():
        source, value = "--workdir", flag_value
    else:
        source = environment_source(WORKDIR_ENVIRONMENT)
        value = os.environ[source] if source else ""
        if not value.strip():
            return None
    usable = ensure_usable_directory(value)
    if not usable:
        raise WorkdirError(f"{source}: cannot create or write to {value}")
    return usable


def resolve_workdir(prompt_function=None, stream=None) -> str:
    """Return the directory new recordings should be written to.

    Callers check explicit_workdir() first: the --workdir flag and the
    FIEDLE400_WORKDIR variable override everything below for a single run.

    Order of precedence:
      1. the configured working directory, when one is stored and usable;
      2. a location the user picks at an interactive first-run prompt;
      3. the current directory.

    The prompt only appears when stdin is a TTY *and* nothing is configured yet.
    In any non-interactive context -- a script, a pipe, CI, a test run -- this
    returns silently rather than blocking on input() for a keystroke that will
    never come. `prompt_function` exists so tests can drive both branches.
    """
    stream = stream or sys.stdout

    configured = get_workdir()
    if configured:
        usable = ensure_usable_directory(configured)
        if usable:
            return usable
        # Configured but unusable (removed drive, deleted folder, permissions).
        # Say so and fall back rather than failing the user's download.
        print(
            f"Configured working directory is not usable: {configured}\n"
            f"Falling back to the current directory.",
            file=stream,
        )
        return os.getcwd()

    if prompt_function is None and not _stdin_is_interactive():
        return os.getcwd()

    chosen = (prompt_function or _prompt_for_workdir)(default_workdir(), stream)
    if not chosen:
        return os.getcwd()

    saved = set_workdir(chosen)
    if saved:
        print(f"Saved to {saved}. Change it any time with: fiedle400 config --workdir <path>", file=stream)
    return chosen


def _stdin_is_interactive() -> bool:
    """True only for a real terminal; False for pipes, redirects and CI."""
    try:
        return bool(sys.stdin) and sys.stdin.isatty()
    except (AttributeError, ValueError):
        return False


def _prompt_for_workdir(default: str, stream) -> str | None:
    """Ask once where recordings should go. Returns None to fall back to the cwd."""
    print("", file=stream)
    print("Recordings will be saved in:", file=stream)
    print(f"  {default}", file=stream)

    try:
        answer = input("Keep this location? [Y/n]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print("", file=stream)
        return None

    if answer in ("", "y", "yes", "j", "ja"):
        return ensure_usable_directory(default)

    while True:
        try:
            entered = input(f"Enter path [{default}]: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("", file=stream)
            return None
        candidate = entered or default
        usable = ensure_usable_directory(candidate)
        if usable:
            return usable
        print(f"  Cannot write to '{candidate}'. Try another path.", file=stream)
