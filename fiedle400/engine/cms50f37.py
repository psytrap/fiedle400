"""Read-only engine for the PO-250 in protocol B (T-105, PROTOCOL_B.md).

It offers the parts of `SerialDeviceEngine`'s interface the CLI uses for `info`, `sessions`
and `download`. Everything that writes to the device (erase, clock) or streams live data is
refused here and never sent: fiedle400 only downloads from the PO-250 (T-061). `AE` (erase)
and `AA` (the PO-400's `FLASH_CLEAR`) are not even in `protocol.cms50f37`.

Built from Contec's protocol spec V7.0, OSCAR's `cms50f37_loader.cpp` and kaivol/pulox (written
against a PO-250), and replayed against a real CMS50F 3.7 download by SpO2 Assistant
(tests/fixtures/cms50f37-download.trace.json). Untested on a real PO-250 (T-105).
"""

import time
from collections.abc import Callable, Collection
from datetime import timedelta
from typing import Any

from ..export import format_elapsed_timestamp
from ..protocol import DeviceInfo, Framing, SessionInfo
from ..protocol import cms50f37 as protocol_b
from .device import IDLE_READ_SLEEP, DownloadCancelledError

REPLY_TIMEOUT = 1.0    # OSCAR waits up to 2 s; the capture answers within about 30 ms
REPLY_DEADLINE = 5.0   # a short reply never takes longer, even on a line that keeps sending (T-114 #4)
QUIET_END = 2.0        # the device just stops sending at the end of a recording (OSCAR: 2 s)
PROGRESS_EVERY = 3600  # samples between progress lines (one hour of recording)
DRAIN_READS = 16       # capped like serial_port._drain(): a line that never stops sending must
                       # not hang _ask() before it even sends its request (T-114 #2 pattern)

Frames = list[protocol_b.Frame]


class Cms50F37Engine:
    """Protocol-B counterpart of `SerialDeviceEngine` (download only)."""

    protocol = "cms50f37"

    def __init__(self, device, background_reader: bool = False):
        self.device = device
        model = getattr(device, "model_string", None)
        self.model: str | None = model if isinstance(model, str) else None
        self._model_asked = self.model is not None
        self.single_erase_unsupported = False
        self.download_warnings: list[str] = []
        self._rest = b""
        self._sleep = time.sleep
        self._clock = time.time

    def close(self):
        self.device.close()

    # --- transport -------------------------------------------------------------------------
    def _send(self, opcode: int, session: int = 0, user: int = 0, debug: bool | int = 0) -> None:
        command = protocol_b.build_command(opcode, session=session, user=user)
        if int(debug) >= 1:
            print(f"[DEBUG OUT] protocol B: {command.hex(' ')}")
        self.device.write_raw(command)

    def _read_frames(self, done: Callable[[Frames], bool], timeout: float = REPLY_TIMEOUT,
                     debug: bool | int = 0, deadline: float | None = None) -> Frames:
        """Reads frames until `done(frames)`, `timeout` seconds without a new byte, or
        `deadline` seconds in all (None: no overall limit, for a download stream)."""
        frames: Frames = []
        last = started = self._clock()
        while not done(frames):
            if deadline is not None and self._clock() - started >= deadline:
                break
            report = self.device.read_report(Framing.REPORT_LENGTH)
            if report:
                last = self._clock()
                if int(debug) >= 2:
                    print(f"[DEBUG IN] protocol B: {bytes(report).hex(' ')}")
                got, self._rest = protocol_b.split_frames(self._rest + bytes(report), strict=True)
                frames.extend(got)
            elif self._clock() - last >= timeout:
                break
            else:
                self._sleep(IDLE_READ_SLEEP)
        return frames

    def _drop_stale_frames(self, debug: bool | int = 0) -> None:
        """Drops any reply still arriving from an earlier request before the next one is sent, so
        a late frame (e.g. recording #1's `A4`) is never taken for the next request's (T-110 #4).

        Capped at `DRAIN_READS` like `serial_port._drain()`: a line that never stops sending
        (T-114 #2) must not hang here before the next request is even sent."""
        self._rest = b""
        for _ in range(DRAIN_READS):
            if not self.device.read_report(Framing.REPORT_LENGTH):
                break
            if int(debug) >= 2:
                print("[DEBUG IN] protocol B: dropped a stale reply")

    def _ask(self, opcode: int, want: int | Collection[int], session: int = 0, user: int = 0, count: int = 1,
             debug: bool | int = 0) -> Frames:
        wanted = set(want) if isinstance(want, (set, frozenset, tuple, list)) else {want}
        self._drop_stale_frames(debug=debug)
        self._send(opcode, session=session, user=user, debug=debug)
        # Every wanted code `count` times (A5 answers with two codes, date and time, T-114 #10).
        return self._read_frames(
            lambda frames: all(sum(1 for frame in frames if frame.code == code) >= count for code in wanted),
            debug=debug, deadline=REPLY_DEADLINE)

    def _hello(self, debug: bool | int = 0) -> bool:
        """`A7` then `A2`: stops any stream, as OSCAR, kaivol and SpO2 Assistant do first.

        Returns whether both got a `0x0C` reply -- the one sign the device answered at all when
        it reports no model string (T-110 #2: selftest must not take "no model" for "no reply")."""
        self._rest = b""
        first = self._ask(protocol_b.HELLO1, protocol_b.REPLY_HELLO, debug=debug)
        second = self._ask(protocol_b.HELLO2, protocol_b.REPLY_HELLO, debug=debug)
        return bool(first) and bool(second)

    # --- queries ---------------------------------------------------------------------------
    def read_raw_report(self, timeout: float = 0.0) -> bytes | None:
        return self.device.read_report(Framing.REPORT_LENGTH)

    def unlock_handshake(self, debug: bool | int = 0) -> int:
        """Protocol B's hello; returns the user number (1: the PO-250 has one user)."""
        self._hello(debug=debug)
        return 1

    def read_model(self, debug: bool | int = 0) -> str | None:
        """Asks `A8` at most once per connection: a device that never sends a model string
        would otherwise cost the full 1 s reply timeout on every call (T-110 #7)."""
        if not self._model_asked:
            frames = self._ask(protocol_b.MODEL, protocol_b.REPLY_MODEL, count=2, debug=debug)
            self.model = protocol_b.model_from_frames(frames)
            self._model_asked = True
        return self.model

    def read_device_info(self, debug: bool | int = 0) -> dict[str, Any]:
        handshake_ok = self._hello(debug=debug)
        info = DeviceInfo()
        info.hardware_id = self.read_model(debug=debug)
        counted = protocol_b.session_count(self._ask(protocol_b.SESSION_COUNT, protocol_b.REPLY_COUNT, debug=debug))
        return {
            "device_info": info,
            "active_user_id": (counted[0] + 1) if counted else 1,
            "rtc_time_text": "not read (protocol B)",
            "handshake_ok": handshake_ok,
        }

    def list_sessions(self, debug: bool | int = 0, attempts: int = 2, retry_delay: float = 0.3) -> list[SessionInfo]:
        for attempt in range(attempts):
            sessions = self._list_sessions_once(debug=debug)
            # None: no A3 reply, worth asking again; [] is a valid "no recordings" (T-114 #9).
            if sessions is not None:
                return sessions
            if attempt < attempts - 1:
                self._sleep(retry_delay)
        return []

    def _list_sessions_once(self, debug: bool | int = 0) -> list[SessionInfo] | None:
        """`A3` (how many recordings), then `A4` (length) and `A5` (start) for each one. None
        when `A3` got no answer."""
        self._hello(debug=debug)
        counted = protocol_b.session_count(self._ask(protocol_b.SESSION_COUNT, protocol_b.REPLY_COUNT, debug=debug))
        if not counted:
            return None
        user, count = counted
        sessions = []
        for index in range(count):
            length = protocol_b.session_length(
                self._ask(protocol_b.SESSION_LENGTH, protocol_b.REPLY_LENGTH, session=index, user=user, debug=debug))
            start = protocol_b.session_start(
                self._ask(protocol_b.SESSION_TIME, (protocol_b.REPLY_DATE, protocol_b.REPLY_TIME),
                          session=index, user=user, debug=debug))
            samples = (length or 0) // protocol_b.BYTES_PER_SAMPLE
            sessions.append(SessionInfo(session_id=index + 1, user_id=user + 1, record_count=samples,
                                        stored_duration_seconds=samples, raw_samples=samples,
                                        timestamp=start.as_datetime() if start else None))
        return sessions

    # --- download --------------------------------------------------------------------------
    def download_session(
        self,
        session_info: SessionInfo,
        debug: bool | int = 0,
        on_progress: Callable[[int, int], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> list[dict[str, Any]]:
        """`A7`, `A2`, then `A6 [session]`; the device streams data frames and goes quiet at the end."""
        expected = session_info.record_count
        base_timestamp = session_info.timestamp
        self._hello(debug=debug)
        self._send(protocol_b.SESSION_DATA, session=session_info.session_id - 1,
                   user=session_info.user_id - 1, debug=debug)

        pairs: list[tuple[int | None, int | None]] = []
        next_note = PROGRESS_EVERY
        cancelled = False

        def done(frames: Frames) -> bool:
            nonlocal next_note, cancelled
            added = False
            while frames:
                new_samples = protocol_b.samples(frames.pop(0))
                if new_samples:
                    pairs.extend(new_samples)
                    added = True
            if added and on_progress is not None:
                total = expected or len(pairs)
                on_progress(min(len(pairs), total), total)
            if cancel_check is not None and cancel_check():
                cancelled = True
                return True
            if len(pairs) >= next_note:
                print(f"  ... {len(pairs):,} of {expected:,} samples")
                next_note += PROGRESS_EVERY
            return expected > 0 and len(pairs) >= expected

        self._read_frames(done, timeout=QUIET_END, debug=debug)
        if cancelled:
            self._send(protocol_b.HELLO1, debug=debug)
            raise DownloadCancelledError("Download cancelled by user.")
        if expected > 0 and len(pairs) >= expected:
            pairs = pairs[:expected]
        self._send(protocol_b.HELLO1, debug=debug)  # stop a stream that may still be running

        records = []
        for index, (spo2, pulse) in enumerate(pairs):
            timestamp_text = (
                (base_timestamp + timedelta(seconds=index)).isoformat()
                if base_timestamp is not None
                else format_elapsed_timestamp(index)
            )
            records.append({
                "session_id": session_info.session_id,
                "user_id": session_info.user_id,
                "block_id": 1,
                "sequence": index,
                "timestamp": timestamp_text,
                "spo2": spo2,
                "heart_rate": pulse,
                "flags": "ok" if spo2 is not None else "probe-out",
            })
        print(f"\nSession #{session_info.session_id} download complete ({len(records)} records).")
        if expected and len(records) < expected:
            warning = (f"the device sent {len(records):,} of the {expected:,} samples it announced for "
                       f"recording #{session_info.session_id}; the rest is missing. Download it again.")
            print(f"WARNING: {warning}")
            self.download_warnings.append(warning)
        return records

    def download_all_sessions(self, target_session: int = 0, download_all: bool = True,
                              timeout_override: float = 0, debug: bool | int = 0,
                              dump_file: str | None = None,
                              records_out: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        if dump_file:
            print("Note: --dump is not supported for the PO-250 (protocol B); use -vv to see the traffic.")
        sessions = self.list_sessions(debug=debug)
        if not download_all and target_session > 0:
            sessions = [session for session in sessions if session.session_id == target_session]
            if not sessions:
                print(f"Recording #{target_session} is not on the device.")
                return []
        if not sessions:
            print("No recordings on the device.")
            return []
        print(f"Found {len(sessions)} session(s) to download: {[session.session_id for session in sessions]}")
        # Filled session by session, so Ctrl+C keeps the finished ones (T-111).
        records: list[dict[str, Any]] = records_out if records_out is not None else []
        for session_info in sessions:
            if timeout_override > 0:
                cap = int(timeout_override)
                session_info.record_count = min(session_info.record_count, cap) if session_info.record_count else cap
                session_info.stored_duration_seconds = session_info.record_count
            print(f"\n---> Requesting Session #{session_info.session_id} ({session_info.duration_text})...")
            records.extend(self.download_session(session_info, debug=debug))
        return records

    # --- refused ---------------------------------------------------------------------------
    def read_packets(self, base_timestamp=None, debug: bool | int = 0) -> list:
        return []  # live mode is out of scope (T-061)

    def read_rtc_time(self, debug: bool | int = 0) -> bytes | None:
        return None

    def set_rtc_time(self, target_date_time=None, debug: bool | int = 0) -> bool:
        print("Setting the clock is not supported for the PO-250 (protocol B).")
        return False

    def set_device_id(self, device_id: str, debug: bool | int = 0) -> str:
        """Never writes Device ID: Protocol B (PO-250) does not support 0x8F 0x03."""
        raise NotImplementedError("Setting the Device ID is not supported for the PO-250 (protocol B).")

    def clear_memory(self, session_id: int = 0, debug: bool | int = 0) -> bool:
        """Never erases: the PO-250 is download-only in fiedle400 (`AE` is never sent)."""
        print("Erase is not supported for the PO-250; erase recordings on the device itself.")
        return False
