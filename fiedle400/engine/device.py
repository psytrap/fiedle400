"""High-level device controller managing streaming, packet detection, and session extraction."""

import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, TextIO

from ..device_helpers import ERASE_REFUSED, erase_supported
from ..protocol import (
    SEVEN_BIT_MASK,
    Commands,
    DeviceInfo,
    Framing,
    Opcode,
    Parsers,
    ResponseHeader,
    SessionInfo,
    calculate_checksum_7bit,
    manual,
    validate_device_id,
)
from ..protocol.commands import SERIES_PULSE, SERIES_SPO2
from .buffer import SerialByteStreamBuffer
from .detector import DecodedPacket, SerialPacketDetector

# The device answers the clock query, but with the same bytes every time (PROTOCOL.md §3.3).
CLOCK_NOT_REPORTED = "not reported by the device"

# T-084: how long a read loop backs off after finding nothing to read. Only applied when a
# read comes back empty -- sleeping unconditionally on every iteration throttles draining below
# the device's burst rate and risks overflowing the kernel's inbound HID report queue (silent
# report loss) on a long, high-volume transfer.
IDLE_READ_SLEEP = 0.005

# T-087: session discovery used to stop dead at 31 slots, undercounting devices with more
# sessions than that. MAX_SESSION_SLOTS is the protocol's own session-index limit: the index
# byte only has 7 usable bits (0..127), the 8th being reserved for command/flag data, not an
# arbitrary safety number. SLOT_READ_ATTEMPTS gives a slow response a few tries before a slot
# is treated as "no more sessions".
MAX_SESSION_SLOTS = 127
SLOT_READ_ATTEMPTS = 3

# T-082/T-085: the `ED 7F` erase reply only confirms the command was accepted, not that the
# flash write has actually committed -- per psytrap, a flat settle delay before the post-erase
# re-list, no poll/retry loop: just give the device more time, then report success or failure
# from that one check.
ERASE_SETTLE_SECONDS = 3.0
SET_TIME_REPLY_TIMEOUT = 0.5  # seconds to wait for the F3 reply to a clock-set (T-111)
SET_DEVICE_ID_REPLY_TIMEOUT = 0.5  # seconds to wait for the FF reply to a Device ID write (P146)

# T-112: a page reply ends after 0.25 s without a new stored frame. This cap only stops a
# runaway loop; it used to be 2 s from the request, which cut off a long reply mid-stream.
PAGE_REPLY_MAX_SECONDS = 120.0

# Background reader thread pacing
READER_IDLE_SLEEP = 0.001
READER_JOIN_TIMEOUT = 1.0
FLUSH_BARRIER_TIMEOUT = 0.2

# Command pacing, retry, and timeout constants
COMMAND_PACE_SECONDS = 0.05
HANDSHAKE_PACE_SECONDS = 0.15
UNLOCK_PACE_SECONDS = 0.2
RESET_INDEX_PACE_SECONDS = 0.08
INFO_QUERY_PACE_SECONDS = 0.1
ERASE_COMMAND_WAIT_SECONDS = 0.5
EB_STREAM_EMPTY_LIMIT = 10
EB_DRAIN_QUIET_SECONDS = 0.20
EB_DRAIN_MAX_SECONDS = 2.0
DEFAULT_FALLBACK_RECORDS = 600
FALLBACK_SESSION_RECORDS = 60
PAGE_FIRST_REPLY_TIMEOUT = 0.35
PAGE_MAX_RETRIES = 2
PAGE_QUIET_END_SECONDS = 0.25
MAX_DOWNLOAD_WINDOWS = 4096
SERIAL_PROFILE_READ_ATTEMPTS = 3

# Protocol arguments, flags, and raw reply signatures
SESSION_TERMINATOR_BIT = 0x40
MODEL_QUERY_ARGS = [0x01]
SERIAL_PROFILE_QUERY_ARGS = [0x03, 0x11]
GEOMETRY_QUERY_ARGS = [0x40, 0x04]
MANUAL_STOP_LIVE_OPCODE = 0x80
MANUAL_STOP_TIMEOUT = 0.1
MANUAL_STOP_QUIET = 0.05
MANUAL_HEADER_TIMEOUT = 0.5
MANUAL_SERIES_ROUND_TIMEOUT = 2.0
MANUAL_ACK_TIMEOUT = 0.3
ERASE_REPLY_MARKER = bytes([ResponseHeader.STORED_DATA, SEVEN_BIT_MASK])
ERASE_REPLY_LENGTH = 7
ERASE_REPLY_STATUS_OFFSET = 5

# T-088: tests that simulate a device at the OS/fd level (hwsim's HidrawSim, the fake `hid`
# module) set this so no background reader thread starts underneath their single-threaded
# fakes, even when they exercise real CLI code that asks for one. Deliberately not an env var:
# scrub_env() (used throughout the test suite to give cli.main() a clean environment) strips
# every FIEDLE400_-prefixed var, so a flag that has to survive that lives here instead.
SIMULATED_DEVICE_ACTIVE = False


class DeviceDisconnectedError(ConnectionError):
    """The device stopped answering reads (unplugged, or the driver failed), T-112."""


class DownloadCancelledError(Exception):
    """The caller cancelled an active session download."""


@dataclass
class _SessionTransferState:
    """Mutable per-session state carried across Auto-mode page windows."""
    session_info: SessionInfo
    base_timestamp: datetime
    target_records: int
    records: list[dict[str, Any]] = field(default_factory=list)
    block_spo2_packets: list[DecodedPacket] = field(default_factory=list)
    block_heart_rate_packets: list[DecodedPacket] = field(default_factory=list)
    last_block_spo2: int | None = None
    last_block_heart_rate: int | None = None
    total_packets: int = 0
    total_sequence_gaps: int = 0
    corrupt_frames: int = 0
    flash_sentinel_hit: bool = False


class SerialDeviceEngine:
    """High-level device controller managing streaming, packet detection, and session extraction."""

    def __init__(self, device, background_reader: bool = False):
        self.device = device
        self.buffer = SerialByteStreamBuffer()
        self.detector = SerialPacketDetector()
        self.dump_file: TextIO | None = None
        self.last_dump_time: float | None = None
        self._is_mock = hasattr(device, "responses")  # test doubles script replies; real devices never do
        self.single_erase_unsupported = False  # set by clear_memory, T-074
        self.download_warnings: list[str] = []  # populated by download_session/download_manual, T-094

        # T-088: an opt-in background thread that continuously drains the HID fd into a queue,
        # decoupled from whatever this engine's caller is doing at the time -- removing read-loop
        # pacing entirely as a possible cause of report loss (see T-084). Off by default and
        # forced off for test doubles (`_is_mock`); real CLI command handlers pass
        # `background_reader=True` explicitly. Nothing else may call `self.device.read_report()`
        # directly once this is on -- everything goes through `_dequeue_report()` instead, so
        # the fd only ever has one reader.
        self._report_queue: queue.Queue[tuple[int, bytes]] = queue.Queue()
        self._sync_cond = threading.Condition()
        self._flush_gen = 0
        self._flushing = False
        self._flush_dropped = 0
        self._last_empty_gen = 0
        self._reader_cycle = 0
        self._reader_error: BaseException | None = None  # why the reader thread stopped, T-112
        self._manual_carry = b""  # a Manual-mode frame cut off at the end of the last read, T-112
        self._reader_thread: threading.Thread | None = None
        self._reader_stop = threading.Event()
        self._use_background_reader = background_reader and not self._is_mock and not SIMULATED_DEVICE_ACTIVE
        if self._use_background_reader:
            self._start_reader_thread()

    def _start_reader_thread(self):
        self._reader_stop.clear()
        self._reader_thread = threading.Thread(target=self._reader_loop, name="fiedle400-hid-reader", daemon=True)
        self._reader_thread.start()

    def _reader_loop(self):
        while not self._reader_stop.is_set():
            with self._sync_cond:
                gen_before_read = self._flush_gen
                flushing_before_read = self._flushing
            try:
                report = self.device.read_report(Framing.REPORT_LENGTH)
            except Exception as error:
                with self._sync_cond:
                    self._reader_error = error  # raised by _dequeue_report once the queue is empty
                    self._reader_cycle += 1
                    self._sync_cond.notify_all()
                break
            with self._sync_cond:
                if report:
                    if not self._flushing and not flushing_before_read and gen_before_read == self._flush_gen:
                        self._report_queue.put((gen_before_read, report))
                    else:
                        self._flush_dropped += 1
                else:
                    self._last_empty_gen = gen_before_read
                self._reader_cycle += 1
                self._sync_cond.notify_all()
                if not report and not self._reader_stop.is_set() and gen_before_read == self._flush_gen:
                    # Wait on the condition instead of time.sleep so a flush or stop wakes immediately.
                    self._sync_cond.wait(timeout=READER_IDLE_SLEEP)

    def _stop_reader_thread(self):
        if self._reader_thread is None:
            return
        self._reader_stop.set()
        with self._sync_cond:
            self._sync_cond.notify_all()
        self._reader_thread.join(timeout=READER_JOIN_TIMEOUT)
        self._reader_thread = None

    def close(self):
        """Stops the background reader thread (if running) and closes the underlying device."""
        self._stop_reader_thread()
        self.device.close()

    def _dequeue_report(self, timeout: float = 0.0) -> bytes | None:
        """Returns the next HID report, or None if none is available within `timeout` seconds.

        With the background reader active, reports already pulled off the fd are served from
        its queue; otherwise (including all test doubles) this reads the driver directly, exactly
        as every call site here did before T-088 -- so nothing changes unless a caller explicitly
        opts in."""
        if not getattr(self, "_use_background_reader", False):
            return self.device.read_report(Framing.REPORT_LENGTH)
        deadline = time.monotonic() + timeout if timeout > 0 else 0.0
        while True:
            try:
                if timeout > 0:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise queue.Empty
                    gen, report = self._report_queue.get(block=True, timeout=remaining)
                else:
                    gen, report = self._report_queue.get_nowait()
            except queue.Empty:
                if self._reader_error is not None:
                    # T-112: a failed read (unplug) used to look like a silent device.
                    raise DeviceDisconnectedError(
                        f"The device stopped answering (unplugged?): {self._reader_error}"
                    ) from self._reader_error
                return None
            if gen < self._flush_gen:
                continue
            return report

    def _flush_before_command(self, debug: bool | int = 0):
        """Synchronizes with the background reader (if active) and drains stale reports before
        writing a new command (T-090, P091).

        When the background reader thread is active, bumps `_flush_gen`, marks `_flushing`, and
        waits for the reader to finish any in-flight `read_report()` and observe an empty read
        at the new generation (bounded by `FLUSH_BARRIER_TIMEOUT`) so stale reports already in
        flight or buffered in the OS cannot bleed into the next command's reply.
        """
        drained = 0
        if getattr(self, "_use_background_reader", False) and self._reader_thread is not None:
            with self._sync_cond:
                self._flush_gen += 1
                current_gen = self._flush_gen
                self._flushing = True
                self._flush_dropped = 0
                self._sync_cond.notify_all()
                try:
                    self._sync_cond.wait_for(
                        lambda: (
                            self._last_empty_gen >= current_gen
                            or self._reader_error is not None
                            or self._reader_stop.is_set()
                        ),
                        timeout=FLUSH_BARRIER_TIMEOUT,
                    )
                finally:
                    self._flushing = False
                    drained += self._flush_dropped
                    self._flush_dropped = 0
                    kept: list[tuple[int, bytes]] = []
                    while True:
                        try:
                            gen, report = self._report_queue.get_nowait()
                        except queue.Empty:
                            break
                        if gen < current_gen:
                            drained += 1
                        else:
                            kept.append((gen, report))
                    for item in kept:
                        self._report_queue.put(item)
                    self._sync_cond.notify_all()
        else:
            while self._dequeue_report():
                drained += 1
        # T-112: a partial frame left from an earlier read would otherwise be glued to the
        # front of the next command's first reply.
        self.buffer.clear()
        self._manual_carry = b""
        if int(debug) >= 1 and drained:
            print(f"[DEBUG] _flush_before_command() dropped {drained} stale report(s)")

    def read_raw_report(self, timeout: float = 0.0) -> bytes | None:
        """Reads one raw HID report with no packet decoding -- for one-off protocol steps (like
        the CLI's initial handshake probe) that need the device's immediate reply directly."""
        return self._dequeue_report(timeout=timeout)

    def _sleep(self, seconds: float):
        if not getattr(self, "_is_mock", False):
            time.sleep(seconds)

    def _log_dump(self, direction: str, report_bytes: bytes, summary: str = ""):
        if self.dump_file is None:
            return
        now = time.time()
        date_time_text = datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        delta_seconds = (now - self.last_dump_time) if self.last_dump_time else 0.0
        self.last_dump_time = now
        hex_text = report_bytes.hex()
        line = f"[{date_time_text}] (Δt={delta_seconds:.3f}s) [{direction:<3}] ({len(report_bytes):>2}B): {hex_text}"
        if summary:
            line += f" | {summary}"
        self.dump_file.write(line + "\n")
        self.dump_file.flush()

    def _write_report(self, report_bytes: bytes, description: str = ""):
        self._log_dump("OUT", report_bytes, description)
        return self.device.write_report(report_bytes)

    def read_packets(self, base_timestamp: datetime | None = None, debug: bool | int = 0) -> list[DecodedPacket]:
        """Reads next available report from physical HID device and detects embedded packet events."""
        report = self._dequeue_report()
        if not report:
            return []

        debug_level = int(debug)
        if debug_level >= 2:
            print(f"[DEBUG IN] Raw HID Frame ({len(report)} bytes): {report.hex()}")

        self.buffer.write(report)
        events = self.detector.detect_and_decode_stream(self.buffer, base_timestamp)

        if self.dump_file is not None:
            summary_parts = []
            if events:
                for event in events:
                    summary_parts.append(f"{event.packet_type} (blk={event.block_id}, seq={event.sequence}, SpO2={event.spo2}, HR={event.heart_rate}, status={event.status_text})")
            summary_text = "; ".join(summary_parts) if summary_parts else "RAW_REPORT"
            self._log_dump("IN", report, summary_text)

        if debug_level >= 1 and events:
            for event in events:
                raw_text = event.raw_payload.hex() if event.raw_payload else "None"
                spo2_text = f"{event.spo2}%" if event.spo2 is not None else "N/A"
                heart_rate_text = f"{event.heart_rate} bpm" if event.heart_rate is not None else "N/A"
                print(f"[DEBUG IN] Packet Type={event.packet_type:<15} | Payload={raw_text:<24} | SpO2={spo2_text:<6} | HR={heart_rate_text:<8} | Status={event.status_text}")
        return events

    def wait_for_packet(
        self,
        expected_types: str | tuple | list | set,
        base_timestamp: datetime | None = None,
        timeout: float = 1.0,
        debug: bool | int = 0,
    ) -> DecodedPacket | None:
        """Reads packets until one with a `packet_type` in `expected_types` arrives, or
        `timeout` seconds pass with no match -- the "wait for the expected reply, discard
        anything else" half of a clean request/response exchange (T-089). Every decoded
        event that doesn't match is simply dropped, same as what every call site below did
        by hand before this existed; it does not resend the request on its own -- callers
        still write their own command first.
        """
        if isinstance(expected_types, str):
            expected_types = (expected_types,)
        deadline = time.time() + timeout
        while time.time() < deadline:
            events = self.read_packets(base_timestamp, debug=debug)
            match = next((event for event in events if event.packet_type in expected_types), None)
            if match is not None:
                return match
            if not events:
                self._sleep(IDLE_READ_SLEEP)
        return None

    def _await_eb_count(self, target_count: int, max_timeout: float, debug: bool | int = 0) -> int:
        """Reads live stream packets until `target_count` 0xEB events arrive, timeout expires, or stream is empty."""
        eb_count = 0
        start_time = time.time()
        empty_count = 0

        while eb_count < target_count and (time.time() - start_time < max_timeout):
            events = self.read_packets(debug=debug)
            if not events:
                empty_count += 1
                if empty_count > EB_STREAM_EMPTY_LIMIT:  # Exit early if device/mock returns no packets
                    break
                # T-084: only back off when there was nothing to read -- sleeping unconditionally
                # here throttles draining below the device's burst rate and risks overflowing the
                # kernel's inbound HID report queue (silent report loss) on a busy stream.
                self._sleep(IDLE_READ_SLEEP)
                continue

            empty_count = 0
            for event in events:
                if event.packet_type == "LIVE_STREAM" or (
                    event.raw_payload and event.raw_payload[0] == ResponseHeader.LIVE_STREAM
                ):
                    eb_count += 1
                    if eb_count >= target_count:
                        break

        if int(debug) >= 1:
            print(f"[DEBUG IN] Received {eb_count}/{target_count} 0xEB stream messages (elapsed: {time.time() - start_time:.2f}s).")
        return eb_count

    def _drain_residual_eb_reports(self, debug: bool | int = 0) -> int:
        """Drains residual 0xEB reports until quiet; keeps any first non-stream report in `self.buffer`."""
        # Drain residual stream reports until none came for 200 ms (T-112: it used to stop after
        # two empty polls, about 5 ms). A non-stream report ends the drain and is kept in the
        # buffer for the next read (T-112: it used to be cleared right after).
        self.buffer.clear()
        drain_start = time.time()
        last_message_time = time.time()
        drained_reports = 0
        while (time.time() - last_message_time < EB_DRAIN_QUIET_SECONDS) and (
            time.time() - drain_start < EB_DRAIN_MAX_SECONDS
        ):
            report = self._dequeue_report()
            if not report:
                self._sleep(IDLE_READ_SLEEP)
                continue
            if report[0] == ResponseHeader.LIVE_STREAM or (
                len(report) >= 3 and report[2] == ResponseHeader.LIVE_STREAM
            ):
                drained_reports += 1
                last_message_time = time.time()
            else:
                self.buffer.write(report)
                break

        if int(debug) >= 1:
            print(f"[DEBUG IN] Drained {drained_reports} residual HID reports.")
        return drained_reports

    def wait_for_eb_stream(self, target_count: int = 10, max_timeout: float = 10.0, debug: bool | int = 0) -> int:
        """Enables periodic streaming (0x9B) and listens until target_count (default 10) 0xEB messages have been reported before starting other communication."""
        stream_command = Commands.query_data_stream()
        if int(debug) >= 1:
            print(f"[DEBUG OUT] Serial Engine Enable Periodic Telemetry (0x9B): {stream_command[:16].hex()}")
            print(f"[DEBUG OUT] Waiting for {target_count} 0xEB live stream messages before starting communication...")

        self._write_report(stream_command, "Enable Telemetry (0x9B)")
        self._sleep(COMMAND_PACE_SECONDS)

        eb_count = self._await_eb_count(target_count, max_timeout, debug=debug)

        # Turn off periodic messages after target_count 0xEB messages arrived
        stop_command = Commands.stop_data_stream()
        if int(debug) >= 1:
            print(f"[DEBUG OUT] Serial Engine Disable Periodic Telemetry (0x9B Stop): {stop_command[:16].hex()}")
        self._write_report(stop_command, "Disable Telemetry (0x9B Stop)")

        self._drain_residual_eb_reports(debug=debug)
        return eb_count

    def _send_segment_ack(self, debug: bool | int = 0) -> None:
        ack_command = Commands.segment_ack()
        if int(debug) >= 1:
            print(f"[DEBUG OUT] Serial Engine Non-Destructive Segment Ack (0x9D 0x02): {ack_command[:16].hex()}")
        self._write_report(ack_command, "Segment Ack (0x9D 0x02)")
        self._sleep(COMMAND_PACE_SECONDS)

    @staticmethod
    def _flush_block_buffers(transfer: _SessionTransferState) -> None:
        if not transfer.block_spo2_packets and not transfer.block_heart_rate_packets:
            return

        pair_count = max(len(transfer.block_spo2_packets), len(transfer.block_heart_rate_packets))
        for i in range(pair_count):
            spo2_event = transfer.block_spo2_packets[i] if i < len(transfer.block_spo2_packets) else None
            heart_rate_event = transfer.block_heart_rate_packets[i] if i < len(transfer.block_heart_rate_packets) else None

            flags = spo2_event.status_text if spo2_event else (heart_rate_event.status_text if heart_rate_event else "ok")
            is_probe_out = "probe-out" in flags or "searching" in flags

            if is_probe_out:
                spo2_value = None
                heart_rate_value = None
            else:
                spo2_value = spo2_event.spo2 if (spo2_event and spo2_event.spo2 is not None) else transfer.last_block_spo2
                heart_rate_value = (
                    heart_rate_event.heart_rate
                    if (heart_rate_event and heart_rate_event.heart_rate is not None)
                    else transfer.last_block_heart_rate
                )
                if spo2_value is not None:
                    transfer.last_block_spo2 = spo2_value
                if heart_rate_value is not None:
                    transfer.last_block_heart_rate = heart_rate_value

            block_id = spo2_event.block_id if spo2_event else (heart_rate_event.block_id if heart_rate_event else 1)
            sequence = spo2_event.sequence if spo2_event else (heart_rate_event.sequence if heart_rate_event else 0)

            transfer.records.append({
                "session_id": transfer.session_info.session_id,
                "user_id": transfer.session_info.user_id,
                "block_id": block_id,
                "sequence": sequence,
                "timestamp": (transfer.base_timestamp + timedelta(seconds=len(transfer.records))).isoformat(),
                "spo2": spo2_value,
                "heart_rate": heart_rate_value,
                "flags": flags,
            })
            if len(transfer.records) >= transfer.target_records:
                break
        transfer.block_spo2_packets.clear()
        transfer.block_heart_rate_packets.clear()

    def _dispatch_page_event(self, transfer: _SessionTransferState, event: DecodedPacket) -> bool:
        """Applies one decoded packet during a stored-page read; returns True if page data arrived."""
        if event.sequence_gap:
            transfer.total_sequence_gaps += 1
        if event.packet_type == "FLASH_SENTINEL":
            transfer.flash_sentinel_hit = True
            return False
        if event.packet_type == "CORRUPT_FRAME":
            transfer.corrupt_frames += 1
            return True
        if event.packet_type != "STORED_BLOCK":
            return False

        transfer.total_packets += 1
        if event.spo2 is not None and event.heart_rate is not None:
            self._flush_block_buffers(transfer)
            is_probe_out = "probe-out" in event.status_text or "searching" in event.status_text
            transfer.records.append({
                "session_id": transfer.session_info.session_id,
                "user_id": transfer.session_info.user_id,
                "block_id": event.block_id,
                "sequence": event.sequence,
                "timestamp": (transfer.base_timestamp + timedelta(seconds=len(transfer.records))).isoformat(),
                "spo2": None if is_probe_out else event.spo2,
                "heart_rate": None if is_probe_out else event.heart_rate,
                "flags": event.status_text,
            })
        elif event.spo2 is not None:
            transfer.block_spo2_packets.append(event)
        elif event.heart_rate is not None:
            transfer.block_heart_rate_packets.append(event)
        elif event.invalid_sample and event.block_id is not None:
            target_list = (
                transfer.block_spo2_packets
                if event.block_id % 2 == 1
                else transfer.block_heart_rate_packets
            )
            target_list.append(event)
        return True

    def _read_series_page(
        self,
        transfer: _SessionTransferState,
        page_index: int,
        data_type: int,
        label: str,
        target_buffer: list[DecodedPacket],
        debug: bool | int = 0,
    ) -> bool:
        """Requests one SpO2 or Pulse page window and drains frames until quiet, complete, or timed out."""
        command = Commands.session_page(
            data_type,
            transfer.session_info.session_id,
            page_index,
            transfer.session_info.user_id,
        )
        if int(debug) >= 1:
            print(f"[DEBUG OUT] Serial Engine {label} Page #{page_index}: {command[:16].hex()}")
        self._write_report(command, f"Request {label} Page #{page_index}")
        self._sleep(COMMAND_PACE_SECONDS)

        page_start = time.time()
        last_packet_time = time.time()
        series_received = False
        retries = 0

        while True:
            now = time.time()
            if not series_received and (now - page_start > PAGE_FIRST_REPLY_TIMEOUT):
                if retries < PAGE_MAX_RETRIES and not self._is_mock:
                    retries += 1
                    page_start = now
                    if int(debug) >= 1:
                        print(f"[DEBUG OUT] Retrying {label} Page #{page_index} (attempt {retries + 1})")
                    self._write_report(command, f"Retry {label} Page #{page_index}")
                else:
                    break
            if series_received and (now - last_packet_time > PAGE_QUIET_END_SECONDS):
                break
            if len(transfer.records) >= transfer.target_records or len(target_buffer) >= transfer.target_records:
                break
            if now - page_start > PAGE_REPLY_MAX_SECONDS:
                break

            events = self.read_packets(transfer.base_timestamp, debug=debug)
            if not events:
                # T-084: only back off when nothing came back -- an unconditional sleep here
                # caps drain rate below the device's burst rate during a long transfer, which
                # risks the kernel's inbound HID report queue overflowing (silent report loss,
                # seen as CORRUPT_FRAME/sequence gaps downstream).
                self._sleep(IDLE_READ_SLEEP)
                continue

            for event in events:
                if self._dispatch_page_event(transfer, event):
                    series_received = True
                    last_packet_time = time.time()
                if transfer.flash_sentinel_hit:
                    return series_received

        return series_received

    def download_session(
        self,
        session_info: SessionInfo,
        debug: bool | int = 0,
        on_progress: Callable[[int, int], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> list[dict[str, Any]]:
        """Downloads stored oximetry session records using SerialPacketDetector engine."""
        if session_info.manual:
            return self.download_manual(
                session_info,
                debug=debug,
                on_progress=on_progress,
                cancel_check=cancel_check,
            )
        session_id = session_info.session_id
        duration_seconds = session_info.duration_seconds
        base_timestamp = session_info.timestamp or datetime.now()

        # Step 1: Flush stale reports & send unlock handshake + storage init
        self._flush_before_command(debug=debug)

        unlock_command = Commands.unlock_handshake()
        init_command = Commands.storage_init()

        if int(debug) >= 1:
            print(f"[DEBUG OUT] Serial Engine Unlock Handshake: {unlock_command[:16].hex()}")
        self._write_report(unlock_command, "Unlock Handshake (0xA7/0xA2)")
        self._sleep(COMMAND_PACE_SECONDS)

        if int(debug) >= 1:
            print(f"[DEBUG OUT] Serial Engine Storage Init: {init_command[:16].hex()}")
        self._write_report(init_command, "Storage Init (0x9D 0x02)")
        self._sleep(COMMAND_PACE_SECONDS)

        self._flush_before_command(debug=debug)  # Flush ACK

        SerialPacketDetector.reset_decoder_state()

        target_records = (
            session_info.record_count
            if session_info.record_count > 0
            else (duration_seconds if duration_seconds > 0 else DEFAULT_FALLBACK_RECORDS)
        )
        transfer = _SessionTransferState(
            session_info=session_info,
            base_timestamp=base_timestamp,
            target_records=target_records,
        )

        # The "page" argument of a 0x9D 0x04 read is the sample offset at which the reply starts
        # (RELEASE_PLAN.md T6): each request continues where the records so far end. One record
        # is one stored sample (T-075), so the offset is the record count. A reply that adds no record
        # (the end marker at offset == stored samples, or silence past it) ends the download.
        dropped_before = self.buffer.dropped_bytes
        last_reported_progress = -1
        for _window in range(MAX_DOWNLOAD_WINDOWS):
            if len(transfer.records) >= transfer.target_records:
                break
            if cancel_check is not None and cancel_check():
                self._send_segment_ack(debug=debug)
                raise DownloadCancelledError("Download cancelled by user.")
            page_index = len(transfer.records)
            records_before = len(transfer.records)
            SerialPacketDetector.reset_decoder_state()

            transfer.flash_sentinel_hit = False
            page_received_packets = self._read_series_page(
                transfer, page_index, SERIES_SPO2, "SpO2", transfer.block_spo2_packets, debug=debug
            )

            if transfer.flash_sentinel_hit:
                self._flush_block_buffers(transfer)
                break

            # Query Pulse page (unless mock has already satisfied target or dual frame)
            if not self._is_mock or (len(transfer.records) < transfer.target_records and not transfer.block_spo2_packets):
                if self._read_series_page(
                    transfer, page_index, SERIES_PULSE, "Pulse", transfer.block_heart_rate_packets, debug=debug
                ):
                    page_received_packets = True

            self._flush_block_buffers(transfer)

            if on_progress is not None and (page_received_packets or len(transfer.records) > records_before):
                current_progress = min(len(transfer.records), transfer.target_records)
                on_progress(current_progress, transfer.target_records)
                last_reported_progress = current_progress
            if cancel_check is not None and cancel_check():
                self._send_segment_ack(debug=debug)
                raise DownloadCancelledError("Download cancelled by user.")

            if not int(debug) >= 1 and page_received_packets:
                print(f"\r[Serial Engine] Downloaded {transfer.total_packets} pkts for Session #{session_id} ({len(transfer.records)}/{transfer.target_records} records)...", end="", flush=True)

            if transfer.flash_sentinel_hit or not page_received_packets or len(transfer.records) >= transfer.target_records:
                break
            if len(transfer.records) == records_before:
                break

        self._flush_block_buffers(transfer)
        if on_progress is not None:
            current_progress = min(len(transfer.records), transfer.target_records)
            if current_progress != last_reported_progress:
                on_progress(current_progress, transfer.target_records)

        # Step 3: Non-destructive segment acknowledgment (0x9D 0x02 0x7F 0x7F 0x7F 0x00 0x00 0x00 0x1C)
        self._send_segment_ack(debug=debug)

        print(f"\nSession #{session_id} download complete ({len(transfer.records)} records, {transfer.total_packets} packets, {transfer.total_sequence_gaps} sequence gaps).")
        dropped = self.buffer.dropped_bytes - dropped_before
        if dropped:
            warning = (f"the receive buffer overflowed during recording #{session_id} ({dropped:,} bytes dropped); "
                       f"some samples are missing. Download it again.")
            print(f"WARNING: {warning}")
            self.download_warnings.append(warning)
        if transfer.corrupt_frames:
            warning = (f"{transfer.corrupt_frames} stored frame(s) failed their checksum and were dropped; "
                       f"Session #{session_id} is missing those samples and its SpO2 and pulse values may be misaligned "
                       f"from that point on. Download it again.")
            print(f"WARNING: {warning}")
            self.download_warnings.append(warning)
        return transfer.records

    def _query_model_descriptor(self, info: DeviceInfo) -> None:
        """Queries 0x81 for firmware version (0x81 reply) or hardware model descriptor (0xF1 reply)."""
        self._write_report(Commands.build_hid(Opcode.MODEL_QUERY, MODEL_QUERY_ARGS), "Model query (0x81)")
        self._sleep(INFO_QUERY_PACE_SECONDS)
        firmware_report = self._dequeue_report()
        if not firmware_report:
            return
        if firmware_report[0] == ResponseHeader.FIRMWARE_VERSION:
            firmware_info = Parsers.parse_device_info(firmware_report)
            if firmware_info.firmware_version:
                info.firmware_version = firmware_info.firmware_version
        elif firmware_report[0] == ResponseHeader.MODEL_DESCRIPTOR:
            # The real device answers 0x81 with the hardware model descriptor (e.g. "50F"), not a firmware version.
            # 8 model bytes only (PROTOCOL.md 0xF1 reply: `F1` + 8 bytes + checksum) -- [1:10] used to
            # include the checksum byte too, invisible with "50F" (its checksum filters out as non-alnum)
            # but leaking an extra alnum character for other model strings (found via the serial emulator).
            model = firmware_report[1:9].decode("ascii", errors="ignore").strip()
            info.hardware_id = "".join(char for char in model if char.isalnum() or char in "-_ ").strip() or None

    def _query_serial_and_profile(self, info: DeviceInfo, debug: bool | int = 0) -> None:
        """Queries 0x8E and reads up to SERIAL_PROFILE_READ_ATTEMPTS direct F1/FE replies."""
        # T-089: NOT migrated to wait_for_packet(). The detector's SERIAL_PROFILE branch only
        # fires on `header == 0x8E` (detector.py:detect_and_decode_stream), but the real reply's
        # first byte is 0xF1 or 0xFE -- which the DEVICE_INFO branch above it (`header in (0x81,
        # 0xFE, 0xF1, 0xF0)`) catches first and parses with parse_device_info(), which never
        # extracts user_profile. So the 16-byte detector path cannot reach parse_serial() for
        # this reply at all; the two paths are not equivalent. Confirmed by a real test
        # regression (lost User Profile String) when this was tried. Stays a direct read.
        # T-112: late replies to the earlier steps are flushed first, and only F1/FE reports
        # are parsed, so a late AD/81 reply cannot overwrite the serial number.
        self._flush_before_command(debug=debug)
        self._write_report(
            Commands.build_hid(Opcode.DEVICE_INFO, SERIAL_PROFILE_QUERY_ARGS),
            "Serial / profile query (0x8E)",
        )
        self._sleep(INFO_QUERY_PACE_SECONDS)
        serial_from_reply = profile_from_reply = None
        for _ in range(SERIAL_PROFILE_READ_ATTEMPTS):
            serial_report = self._dequeue_report()
            if serial_report and serial_report[0] in (ResponseHeader.MODEL_DESCRIPTOR, ResponseHeader.USER_PROFILE):
                serial_number, user_profile = Parsers.parse_serial(serial_report)
                # The first answer wins; a later report is a late reply to something else.
                serial_from_reply = serial_from_reply or serial_number
                profile_from_reply = profile_from_reply or user_profile
        if serial_from_reply:
            info.serial_number = serial_from_reply
        if profile_from_reply:
            info.device_id = profile_from_reply
            info.user_profile = profile_from_reply
        self._sleep(COMMAND_PACE_SECONDS)

    def read_device_id(self, debug: bool | int = 0) -> str | None:
        """Queries 8E 03 11 and returns the stripped PO-400 Device ID, or None if not reported."""
        info = DeviceInfo()
        self._query_serial_and_profile(info, debug=debug)
        return info.device_id

    def set_device_id(self, device_id: str, debug: bool | int = 0) -> str:
        """Writes the 7-character PO-400 Device ID via 0x8F 0x03, verifies 0xFF 0x00 ACK,
        and re-reads 8E 03 11 to confirm persistence."""
        validated = validate_device_id(device_id)

        unlock_command = Commands.unlock_handshake()
        if int(debug) >= 1:
            print(f"[DEBUG OUT] Serial Engine Unlock Handshake: {unlock_command[:16].hex()}")
        self._write_report(unlock_command, "Unlock Handshake (0xA7/0xA2)")
        self._sleep(HANDSHAKE_PACE_SECONDS)
        self._flush_before_command(debug=debug)

        set_command = Commands.set_device_id(validated)
        if int(debug) >= 1:
            print(f"[DEBUG OUT] Serial Engine Set Device ID (0x8F 0x03): {set_command[:16].hex()}")
        self._write_report(set_command, "Set Device ID (0x8F 0x03)")

        ack_event = self.wait_for_packet(
            "SET_DEVICE_INFO_ACK",
            timeout=SET_DEVICE_ID_REPLY_TIMEOUT,
            debug=debug,
        )
        if ack_event is None:
            raise RuntimeError("The device did not confirm the new Device ID (no 0xFF ACK).")
        if ack_event.status_flags != 0:
            raise RuntimeError(
                f"The device rejected the Device ID change (0xFF status=0x{ack_event.status_flags:02X})."
            )

        confirmed = self.read_device_id(debug=debug)
        expected = validated.strip()
        if confirmed is not None and confirmed != expected:
            raise RuntimeError(
                f"Device ID write ACKed, but read-back returned '{confirmed}' instead of '{expected}'."
            )
        return confirmed or expected

    def read_device_info(self, debug: bool | int = 0) -> dict[str, Any]:
        """Queries and returns device hardware, firmware, RTC clock, user profile, and geometry info."""
        info = DeviceInfo()
        active_user_id = 1
        rtc_time_text = "N/A"

        # Step 1: Send Unlock Handshake & Storage Negotiation (0xA7 + 0xA2)
        self._write_report(Commands.unlock_handshake(), "Unlock Handshake (0xA7/0xA2)")
        self._sleep(HANDSHAKE_PACE_SECONDS)
        negotiate_reply = self._dequeue_report()
        if negotiate_reply:
            active_user_id = Parsers.parse_user_id(negotiate_reply)

        # Step 2: Query RTC Clock (0x82)
        self._write_report(Commands.read_time(), "Read RTC (0x82)")
        self._sleep(HANDSHAKE_PACE_SECONDS)
        events = self.read_packets(debug=debug)
        if any(event.packet_type == "RTC_RESPONSE" for event in events):
            rtc_time_text = CLOCK_NOT_REPORTED

        # Step 3: Query Info (0xAD)
        self._write_report(Commands.build_hid(Opcode.HARDWARE_INFO), "Device info (0xAD)")
        self._sleep(HANDSHAKE_PACE_SECONDS)
        report = self._dequeue_report()
        if report:
            parsed_info = Parsers.parse_device_info(report)
            if parsed_info.firmware_version:
                info.firmware_version = parsed_info.firmware_version
            if parsed_info.serial_number:
                info.serial_number = parsed_info.serial_number

        # Step 4: Query 0x81 (Firmware Version / Hardware Model Descriptor Query)
        self._query_model_descriptor(info)

        # Step 5: Query 0x8E (Serial Number / User Profile Query)
        self._query_serial_and_profile(info, debug=debug)

        # Step 6: Query 0x9E (Extended Storage Architecture Query)
        # T-089: migrated onto wait_for_packet() -- Parsers.parse_geometry() only ever reads
        # offsets 0..2, so the detector's 16-byte GEOMETRY_INFO chunk and the old 64-byte
        # direct parse are equivalent. A/B-tested against real hardware: both report "not
        # reported by the device" for this field (pre-existing, not a migration regression).
        self._write_report(Commands.build_hid(Opcode.GEOMETRY_QUERY, GEOMETRY_QUERY_ARGS), "Storage geometry (0x9E)")
        geometry_event = self.wait_for_packet("GEOMETRY_INFO", timeout=INFO_QUERY_PACE_SECONDS, debug=debug)
        if geometry_event and geometry_event.device_info and geometry_event.device_info.flash_geometry:
            info.flash_geometry = geometry_event.device_info.flash_geometry

        return {
            "device_info": info,
            "active_user_id": active_user_id,
            "rtc_time_text": rtc_time_text,
        }

    def list_sessions(self, debug: bool | int = 0, attempts: int = 3, retry_delay: float = 0.3) -> list[SessionInfo]:
        """Queries device session index table using packet detection.

        An empty result is known to show up sporadically even when the device does have
        stored sessions (a transient/first-command USB hiccup, T-078) -- so an empty read is
        retried up to `attempts` times, a short `retry_delay` apart, before it's trusted and
        returned. A real empty device (no sessions at all) retries the same number of times
        and still correctly comes back empty, so this only protects against false negatives.
        """
        for attempt in range(1, attempts + 1):
            sessions = self._list_sessions_once(debug=debug)
            if sessions:
                return sessions
            if attempt < attempts:
                if int(debug) >= 1:
                    print(f"[DEBUG] list_sessions came back empty (attempt {attempt}/{attempts}), retrying...")
                self._sleep(retry_delay)
        return sessions

    def _list_sessions_once(self, debug: bool | int = 0) -> list[SessionInfo]:
        self._write_report(Commands.unlock_handshake(), "Unlock Handshake (0xA7/0xA2)")
        self._sleep(HANDSHAKE_PACE_SECONDS)
        self._flush_before_command(debug=debug)  # Flush ACK

        self._write_report(Commands.reset_session_index(), "Reset session index (0x9C 80)")
        self._sleep(RESET_INDEX_PACE_SECONDS)
        self._flush_before_command(debug=debug)  # Flush ACK

        session_map = {}
        # T-087: this upper bound is a safety net against a runaway loop, not a real limit on
        # how many sessions a device can hold -- actual termination is the 0x40 terminator bit
        # below, or SLOT_READ_ATTEMPTS misses in a row (a device with no more sessions to report).
        for slot in range(1, MAX_SESSION_SLOTS + 1):
            self._write_report(Commands.query_sessions(), f"Session index slot {slot} (0x9C)")
            # SLOT_READ_ATTEMPTS misses in a row at 0.05s apiece -- same total budget as before
            # this used wait_for_packet(), just polled more finely instead of in 3 fixed steps.
            ec_event = self.wait_for_packet(
                "SESSION_INDEX",
                timeout=SLOT_READ_ATTEMPTS * COMMAND_PACE_SECONDS,
                debug=debug,
            )

            if not ec_event or not ec_event.session_info:
                break

            session = ec_event.session_info
            if session.record_count > 0 or session.timestamp:
                session_map[session.session_id] = session

            if ec_event.raw_payload and len(ec_event.raw_payload) > 1 and (ec_event.raw_payload[1] & SESSION_TERMINATOR_BIT):
                break

        sessions = sorted(list(session_map.values()), key=lambda entry: entry.session_id)
        if not sessions:
            # A device in Manual recording mode lists nothing here; its one recording has its own
            # header query (PROTOCOL.md 3.14, T-042). Asked only when the Auto list is empty.
            header = self.read_manual_header(debug=debug)
            if header is not None and header.samples > 0:
                sessions.append(SessionInfo(session_id=1, user_id=1, record_count=header.samples,
                                            stored_duration_seconds=header.samples, timestamp=header.start,
                                            raw_samples=header.samples, manual=True))
        return sessions

    # --- Manual mode (PROTOCOL.md 3.14, T-042) ---------------------------------------------------
    def _manual_frames(self, done, timeout: float = 1.0, quiet: float = 0.3, debug: bool | int = 0) -> list[bytes]:
        """Reads reports until done(frames) is true, nothing new came for `quiet` s, or `timeout` s passed."""
        got: list[bytes] = []
        start = last = time.time()
        while time.time() - start < timeout and time.time() - last < quiet:
            report = self._dequeue_report()
            if report:
                self._log_dump("IN", report, "manual mode")
                if int(debug) >= 2:
                    print(f"[DEBUG IN] Raw HID Frame ({len(report)} bytes): {report.hex()}")
                new, self._manual_carry = manual.split_frames(self._manual_carry + bytes(report))
                if new:
                    got.extend(new)
                    last = time.time()
                    if done(got):
                        break
            else:
                self._sleep(IDLE_READ_SLEEP)
        return got

    def read_manual_header(self, debug: bool | int = 0) -> manual.ManualHeader | None:
        """Asks for the Manual-mode recording's header (`A0`); None when the device does not answer."""
        self._flush_before_command(debug=debug)
        self._write_report(manual.header_query(), "Manual header (0xA0)")
        got = self._manual_frames(
            lambda frames: any(frame[0] == manual.HEADER for frame in frames),
            timeout=MANUAL_HEADER_TIMEOUT,
            debug=debug,
        )
        header = next((manual.parse_header(frame) for frame in got if frame[0] == manual.HEADER), None)
        if int(debug) >= 1:
            print(f"[DEBUG IN] Manual header: {header}")
        return header

    MAX_CONSECUTIVE_STALLS = 20  # T-094: give up only after this many *consecutive* no-progress resumes

    @staticmethod
    def _consume_manual_batch(
        reply: int,
        got: list[bytes],
        values: list[int],
        pending: dict[int, list[int]],
    ) -> bool:
        """Applies one round of Manual-mode subframes against `values` and out-of-order cache `pending`."""
        progressed = False
        for frame in (frame for frame in got if frame[0] == reply):
            expected = len(values) // manual.SAMPLES_PER_SUBFRAME
            sequence = manual.subframe_sequence(frame)
            if sequence == expected:
                values.extend(manual.decode_subframe(frame))
                progressed = True
            elif sequence > expected and sequence not in pending:
                pending[sequence] = manual.decode_subframe(frame)
            # seq < expected: a stale repeat of a subframe we already have -- nothing to do.
        expected = len(values) // manual.SAMPLES_PER_SUBFRAME
        while expected in pending:
            values.extend(pending.pop(expected))
            progressed = True
            expected = len(values) // manual.SAMPLES_PER_SUBFRAME
        return progressed

    def _manual_series(
        self,
        opcode: int,
        reply: int,
        samples: int,
        debug: bool | int = 0,
        on_progress: Callable[[int, int], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> list[int]:
        """One series, 27 values per subframe. A missing subframe is asked for again from where
        the series broke off, as SpO2 Assistant does (`9N 7F`, then `9N 00` from that subframe).

        T-094: a batch of frames from one read round is no longer abandoned at the first
        out-of-order subframe. On real hardware, subframes routinely arrive with small gaps
        (e.g. 0,1,2,4,5,7,8 -- 3 and 6 missing) even outside a resume, and after a resume the
        freshly-requested subframe often arrives interleaved with stale ones still in flight
        from before the stop took effect, in any order. The old code treated the *first*
        out-of-order frame as "the rest of this batch is junk" and broke out of the loop,
        permanently discarding the actually-needed in-order frame sitting right after it --
        which is why real downloads stalled almost immediately and never recovered even with
        many resumes.

        A subframe that arrives ahead of `expected` is now cached (by subframe number) instead
        of being thrown away -- it was real, already-received data; discarding it just meant
        re-requesting it later over another explicit stop/resume round-trip, which is what made
        every gap costly. `expected` is drained against that cache (possibly several subframes
        at once, including ones unlocked earlier in the same batch regardless of arrival order)
        before falling back to asking the device again.

        A resume (stop + re-request) is only issued when a whole round made zero progress, and
        gives up only after `MAX_CONSECUTIVE_STALLS` *consecutive* no-progress rounds, reset on
        any progress -- not a fixed total budget that a single early gap could exhaust."""
        values: list[int] = []
        self._write_report(manual.series_request(opcode), f"Manual series (0x{opcode:02X})")
        consecutive_stalls = 0
        pending: dict[int, list[int]] = {}  # subframe seq -> decoded values, received ahead of `expected`

        def enough(frames) -> bool:
            if cancel_check is not None and cancel_check():
                return True
            # T-112: count each needed subframe once; stale repeats (seq < expected) and
            # duplicates used to count too and ended the round early.
            expected = len(values) // manual.SAMPLES_PER_SUBFRAME
            sequences = {manual.subframe_sequence(frame) for frame in frames if frame[0] == reply}
            new = {sequence for sequence in sequences | set(pending) if sequence >= expected}
            return len(values) + manual.SAMPLES_PER_SUBFRAME * len(new) >= samples

        while len(values) < samples:
            if cancel_check is not None and cancel_check():
                self._write_report(manual.series_end(opcode), f"Manual series stop (0x{opcode:02X} 7F)")
                raise DownloadCancelledError("Download cancelled by user.")
            got = self._manual_frames(enough, timeout=MANUAL_SERIES_ROUND_TIMEOUT, debug=debug)
            if cancel_check is not None and cancel_check():
                self._write_report(manual.series_end(opcode), f"Manual series stop (0x{opcode:02X} 7F)")
                raise DownloadCancelledError("Download cancelled by user.")
            progressed = self._consume_manual_batch(reply, got, values, pending)
            if progressed and on_progress is not None:
                on_progress(min(len(values), samples), samples)
            if len(values) >= samples:
                break
            if progressed:
                consecutive_stalls = 0
                continue  # the stream is flowing -- keep reading, no need to interrupt it
            consecutive_stalls += 1
            if consecutive_stalls > self.MAX_CONSECUTIVE_STALLS:
                break
            expected = len(values) // manual.SAMPLES_PER_SUBFRAME
            if int(debug) >= 1:
                print(f"[DEBUG OUT] Manual series 0x{opcode:02X}: asking again from subframe {expected} "
                      f"(stall {consecutive_stalls}/{self.MAX_CONSECUTIVE_STALLS})")
            self._write_report(manual.series_end(opcode), f"Manual series stop (0x{opcode:02X} 7F)")
            self._write_report(manual.series_request(opcode, expected), f"Manual series (0x{opcode:02X}) from {expected}")
            if not got:
                self._sleep(COMMAND_PACE_SECONDS)
        return values[:samples]

    def download_manual(
        self,
        session_info: SessionInfo,
        debug: bool | int = 0,
        on_progress: Callable[[int, int], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> list[dict[str, Any]]:
        """Downloads the Manual-mode recording: SpO2 (`A3`), ack (`A7 01`), pulse (`A2`), ack (`A7 00`),
        then `A3 7F` / `A2 7F` to end. Read-only: nothing here erases the recording."""
        samples = session_info.record_count
        base_timestamp = session_info.timestamp or datetime.now()
        self._flush_before_command(debug=debug)
        self._write_report(
            bytes([MANUAL_STOP_LIVE_OPCODE]) + bytes(Framing.REPORT_LENGTH - 1),
            "Stop live stream (0x80)",
        )
        self._manual_frames(lambda frames: False, timeout=MANUAL_STOP_TIMEOUT, quiet=MANUAL_STOP_QUIET)

        spo2_progress = (lambda current, total: on_progress(min(current // 2, samples), samples)) if on_progress is not None else None
        pulse_progress = (lambda current, total: on_progress(min((samples + current) // 2, samples), samples)) if on_progress is not None else None

        spo2 = self._manual_series(
            manual.SPO2_REQUEST,
            manual.SPO2_DATA,
            samples,
            debug=debug,
            on_progress=spo2_progress,
            cancel_check=cancel_check,
        )
        self._write_report(manual.block_ack(True), "Manual SpO2 done (0xA7 01)")
        self._manual_frames(
            lambda frames: any(frame[0] == manual.BLOCK_ACK for frame in frames),
            timeout=MANUAL_ACK_TIMEOUT,
        )
        pulse = self._manual_series(
            manual.PULSE_REQUEST,
            manual.PULSE_DATA,
            samples,
            debug=debug,
            on_progress=pulse_progress,
            cancel_check=cancel_check,
        )
        self._write_report(manual.block_ack(False), "Manual pulse done (0xA7 00)")
        self._manual_frames(
            lambda frames: any(frame[0] == manual.BLOCK_ACK for frame in frames),
            timeout=MANUAL_ACK_TIMEOUT,
        )
        self._write_report(manual.series_end(manual.SPO2_REQUEST), "Manual end (0xA3 7F)")
        self._write_report(manual.series_end(manual.PULSE_REQUEST), "Manual end (0xA2 7F)")

        out = []
        for i, (spo2_value, pulse_value) in enumerate(manual.records(spo2, pulse, samples)):
            out.append({
                "session_id": session_info.session_id,
                "user_id": session_info.user_id,
                "block_id": 1,
                "sequence": i // manual.SAMPLES_PER_SUBFRAME,
                "timestamp": (base_timestamp + timedelta(seconds=i)).isoformat(),
                "spo2": spo2_value,
                "heart_rate": pulse_value,
                "flags": "ok" if spo2_value is not None else "probe-out",
            })
        missing = samples - min(len(spo2), len(pulse))
        print(f"\nManual recording download complete ({len(out)} records).")
        if missing > 0:
            warning = (f"the device sent {missing} sample(s) fewer than its header announced; "
                       f"those seconds are empty. Download it again.")
            print(f"WARNING: {warning}")
            self.download_warnings.append(warning)
        return out

    def download_all_sessions(
        self,
        target_session: int = 0,
        download_all: bool = True,
        timeout_override: float = 0,
        debug: bool | int = 0,
        dump_file: str | None = None,
        records_out: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Extracts stored records for targeted or all session IDs.

        `records_out`, when given, is filled session by session and returned, so a caller
        interrupted by Ctrl+C still has the sessions that finished (T-111)."""
        if dump_file:
            self.dump_file = open(dump_file, "w", encoding="utf-8")
            self.last_dump_time = time.time()
            self.dump_file.write("# Pulsox PO-400 Session Download HID Frame Trace Dump\n")
            self.dump_file.write(f"# Generated: {datetime.now().isoformat()}\n\n")

        try:
            session_list = self.list_sessions(debug=debug)

            if not download_all and target_session > 0:
                matched = [session for session in session_list if session.session_id == target_session]
                if matched:
                    session_list = matched
                else:
                    print(f"Target Session #{target_session} not found in index table; using default bounds...")
                    session_list = [
                        SessionInfo(
                            session_id=target_session,
                            user_id=1,
                            record_count=FALLBACK_SESSION_RECORDS,
                            stored_duration_seconds=FALLBACK_SESSION_RECORDS,
                        )
                    ]

            if not session_list:
                print("No active session table returned; defaulting to downloading Session #1...")
                session_list = [
                    SessionInfo(
                        session_id=1,
                        user_id=1,
                        record_count=FALLBACK_SESSION_RECORDS,
                        stored_duration_seconds=FALLBACK_SESSION_RECORDS,
                    )
                ]

            session_ids = [session.session_id for session in session_list]
            print(f"Found {len(session_list)} session(s) to download: {session_ids}")

            total_records = records_out if records_out is not None else []
            for session_info in session_list:
                session_id = session_info.session_id
                duration_text = session_info.duration_text
                print(f"\n---> Requesting Session #{session_id} Data Blocks ({duration_text})...")

                if timeout_override > 0:
                    # -t/--timeout caps the download at that many seconds (= records, 1 per second).
                    timeout_cap = int(timeout_override)
                    session_info.stored_duration_seconds = min(session_info.stored_duration_seconds, timeout_cap) if session_info.stored_duration_seconds > 0 else timeout_cap
                    if session_info.record_count > 0:
                        session_info.record_count = min(session_info.record_count, timeout_cap)

                records = self.download_session(session_info, debug=debug)
                total_records.extend(records)

            print(f"\nDownload complete. Total records collected across all sessions: {len(total_records)}")
            return total_records
        finally:
            if self.dump_file:
                self.dump_file.close()
                self.dump_file = None

    def read_rtc_time(self, debug: bool | int = 0) -> bytes | None:
        """Sends the clock query and returns the raw 0xF2 reply, or None if none came.

        The reply has been the same 8 bytes in every recording (PROTOCOL.md §3.3), so it
        is returned as is rather than decoded into a time.
        """
        read_command = Commands.read_time()
        if int(debug) >= 1:
            print(f"[DEBUG OUT] Serial Engine Read RTC: {read_command[:16].hex()}")
        self._write_report(read_command, "Read RTC (0x82)")
        rtc_event = self.wait_for_packet("RTC_RESPONSE", timeout=HANDSHAKE_PACE_SECONDS, debug=debug)
        return rtc_event.raw_payload if rtc_event else None

    def set_rtc_time(self, target_date_time: datetime | None = None, debug: bool | int = 0) -> bool:
        """Sets device RTC timestamp."""
        unlock_command = Commands.unlock_handshake()
        if int(debug) >= 1:
            print(f"[DEBUG OUT] Serial Engine Unlock Handshake: {unlock_command[:16].hex()}")
        self._write_report(unlock_command, "Unlock Handshake (0xA7/0xA2)")
        self._sleep(HANDSHAKE_PACE_SECONDS)
        self._flush_before_command(debug=debug)  # Flush ACK

        set_command = Commands.set_time(target_date_time)
        if int(debug) >= 1:
            print(f"[DEBUG OUT] Serial Engine Set RTC: {set_command[:16].hex()}")
        self._write_report(set_command, "Set RTC (0x83)")
        return self._wait_for_set_time_reply(debug=debug)

    def _wait_for_set_time_reply(self, timeout: float = SET_TIME_REPLY_TIMEOUT, debug: bool | int = 0) -> bool:
        """True only when the device answers the clock-set with its own reply, `F3 ...`
        (`F3 00 73` to the vendor's SET_RTC, PROTOCOL.md §3.3). Before T-111 any decoded
        event counted, including a stale stream report or a bare `F0 70`. The detector has
        no packet type for `F3`, so the raw reports are checked."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            report = self._dequeue_report(timeout=IDLE_READ_SLEEP)
            if not report:
                if not getattr(self, "_use_background_reader", False):
                    self._sleep(IDLE_READ_SLEEP)
                continue
            if int(debug) >= 1:
                print(f"[DEBUG IN] Set RTC reply: {bytes(report[:16]).hex()}")
            if report[0] == ResponseHeader.SET_RTC_ACK:
                return True
        return False

    def unlock_handshake(self, debug: bool | int = 0) -> int:
        """Executes unlock handshake (0xA7) & storage negotiation (0xA2) and returns active User ID.

        T-089: left as a raw, unfiltered read rather than migrated onto wait_for_packet(). The
        detector has no packet type for this reply, and -- unlike the erase/session/RTC replies
        -- there's no other packet type it could realistically be confused with in practice, so
        the risk this ticket exists to address isn't really present here. Revisit only if that
        stops being true.
        """
        unlock_command = Commands.unlock_handshake()
        if int(debug) >= 1:
            print(f"[DEBUG OUT] Serial Engine Unlock Handshake: {unlock_command[:16].hex()}")
        self._write_report(unlock_command, "Unlock Handshake (0xA7/0xA2)")
        self._sleep(UNLOCK_PACE_SECONDS)
        report = self._dequeue_report()
        if report:
            if int(debug) >= 1:
                print(f"[DEBUG IN] Handshake Response: {report[:16].hex()}")
            return Parsers.parse_user_id(report)
        return 1

    def clear_memory(self, session_id: int = 0, debug: bool | int = 0) -> bool:
        """Erases one recording (`session_id` > 0) or all of them -- dispatches to `_clear_auto()`
        or `_clear_manual()` depending on which kind of recording `session_id` (or "erase all")
        actually refers to on the device right now.

        A Manual-mode recording (there is at most one, T-042) is erased separately, with the
        `A1`/`D1` sequence from PROTOCOL.md 3.14 G (T-072/T-073); everything else goes
        through the Auto-mode `9D` sequence (PROTOCOL.md 3.13).

        Defense-in-depth safety guard: refuses to erase any device that exposes descriptor
        metadata and is not a PO-400 USB HID device (28E9:028A).
        """
        if hasattr(self.device, "get_descriptor_info") and not erase_supported(self.device):
            print(ERASE_REFUSED)
            return False
        before = self.list_sessions(debug=debug)
        manual_target = next((session for session in before if session.manual and (session_id <= 0 or session.session_id == session_id)), None)
        if manual_target is not None:
            return self._clear_manual(debug=debug)
        return self._clear_auto(session_id, before, debug=debug)

    def _clear_auto(self, session_id: int, before: list[SessionInfo], debug: bool | int = 0) -> bool:
        """Erases Auto-mode recording(s): `9D 7F 7F 7F 7F` for all (`_clear_auto_all`), or for
        one, `9D 7F 02 [user] [entry]` (pulse series) then `9D 7F 01 [user] [entry]` (SpO2
        series) once the device has confirmed the first (`_clear_auto_entry`), as the vendor
        tool does.

        Like the vendor tool, it lists the recordings (`before`, from `clear_memory()`) and opens
        the storage transfer (`9D 02`) first -- unconditionally (T-092): even when nothing in
        `before` matches `session_id`, it still goes through the same wire sequence rather than
        returning without ever talking to the device. For "erase all" that's harmless either way
        (there's always a valid `delete_all` to send, erasing nothing on an already-empty device
        is a no-op) -- `_clear_auto_all()` runs regardless of whether `targets` is empty. For a
        single `session_id` that matches nothing, there is no `(user_id, session_id)` pair to
        build a `delete_entry` command from, so that one step is genuinely not possible to send;
        the transfer is still opened, the delete step is just skipped.

        Afterwards it lists the recordings again: returns True only if what should be gone is
        gone. For erase-all (`session_id <= 0`), a non-zero `ED 7F` status fails immediately,
        and an empty re-list without an explicit `ED 7F` status `0` ACK requires a read-only
        liveness probe (`_device_is_responsive()`) so a silent or powered-off device cannot
        produce a false-positive success (P147). For a no-match single `session_id`, "gone"
        can't be judged by timestamp (nothing was ever targeted), so it falls back to the
        original check: no Auto-mode session with that id exists afterward.
        """
        targets = [session for session in before if not session.manual and (session_id <= 0 or session.session_id == session_id)]
        if int(debug) >= 1 and not targets:
            print("[DEBUG] Nothing matches the erase target -- opening the transfer anyway.")

        self._write_report(Commands.storage_init(), "Storage Init (0x9D 0x02)")
        self._sleep(COMMAND_PACE_SECONDS)
        self._flush_before_command(debug=debug)
        erase_status: int | None = None
        if session_id > 0:
            if targets:
                self._clear_auto_entry(targets[0], debug=debug)
            elif int(debug) >= 1:
                print(f"[DEBUG] No entry for session {session_id} to delete -- skipping the delete step.")
        else:
            erase_status = self._clear_auto_all(debug=debug)
            if erase_status is not None and erase_status != 0:
                return False

        self._sleep(ERASE_SETTLE_SECONDS)
        after = [session for session in self.list_sessions(debug=debug) if not session.manual]
        if session_id > 0 and not targets:
            return not any(session.session_id == session_id for session in after)
        if session_id <= 0:
            if after:
                return False
            if erase_status == 0:
                return True
            return self._device_is_responsive(debug=debug)
        # T-112: entries are renumbered after a delete, and a start time may be missing or
        # shared by two recordings, so count matching recordings instead of looking one up:
        # the erase worked when one fewer recording looks like the target than before.
        target = targets[0]

        def looks_like_target(session) -> bool:
            return (session.user_id, session.timestamp, session.record_count) == \
                (target.user_id, target.timestamp, target.record_count)

        matching_before = sum(1 for session in before if not session.manual and looks_like_target(session))
        matching_after = sum(1 for session in after if looks_like_target(session))
        return matching_after < matching_before

    def _device_is_responsive(self, debug: bool | int = 0) -> bool:
        """Read-only liveness probe confirming the device is still awake and answering.

        Used when an erase command got no explicit status ACK (`ED 7F` / `D1`) and the
        post-erase session listing came back empty -- distinguishes a real empty flash
        from a silent, powered-off, or wedged device (P147).
        """
        self._flush_before_command(debug=debug)
        if self.read_rtc_time(debug=debug) is not None:
            return True
        return self.read_device_id(debug=debug) is not None

    def _clear_auto_all(self, debug: bool | int = 0) -> int | None:
        """Sends the "erase all" step (`9D 7F`) and returns its erase-reply status byte
        (0 = done), or None if no `ED 7F` reply came. Verification (did it actually disappear)
        happens back in `_clear_auto()`."""
        command, description = Commands.delete_all(), "Delete All (0x9D 0x7F)"
        if int(debug) >= 1:
            print(f"[DEBUG OUT] {description}: {command[:16].hex()}")
        self._write_report(command, description)
        self._sleep(ERASE_COMMAND_WAIT_SECONDS)
        status = self._erase_status()
        if int(debug) >= 1:
            print(f"[DEBUG] Erase reply status: {'none' if status is None else status}")
        return status

    def _clear_auto_entry(self, target: SessionInfo, debug: bool | int = 0) -> None:
        """Sends the two-step single-entry delete for `target` -- pulse series (`9D 7F 02 [user]
        [entry]`), then SpO2 series (`9D 7F 01 [user] [entry]`) -- each gated on the previous
        step's erase-reply status, as the vendor tool does. If the device does not answer the
        first step with a real erase reply (a real PO-400 answers it with the generic `F0 70`
        ack only and erases nothing, T-074), this stops there and sets
        `single_erase_unsupported` instead of sending the second step.
        """
        steps = [(Commands.delete_entry(target.user_id, target.session_id, series),
                  f"Delete user {target.user_id} entry {target.session_id}, series {series} (0x9D 0x7F 0x0{series})")
                 for series in (SERIES_PULSE, SERIES_SPO2)]
        for step_number, (command, description) in enumerate(steps):
            if int(debug) >= 1:
                print(f"[DEBUG OUT] {description}: {command[:16].hex()}")
            self._write_report(command, description)
            self._sleep(ERASE_COMMAND_WAIT_SECONDS)
            status = self._erase_status()
            if int(debug) >= 1:
                print(f"[DEBUG] Erase reply status: {'none' if status is None else status}")
            if status not in (None, 0):
                break
            if status is None and step_number == 0:
                self.single_erase_unsupported = True
                break

    def _clear_manual(self, debug: bool | int = 0) -> bool:
        """Erases the Manual-mode recording with SpO2.exe's `A1`/`D1` sequence (PROTOCOL.md
        3.14 G, T-072/T-073): `A1 00`, then `A1 01` unless the first step returned a non-zero
        error status (continuing on status 0 or no reply). `A1 04` (third series) is not sent --
        Manual mode has no known way to tell whether it applies. Verified by listing again
        afterwards, requiring a live-device check when no explicit `D1` status `0` confirmed
        both steps (P147).
        """
        statuses: list[int | None] = []
        for step in (0, 1):
            description = f"Manual delete step 0x{step:02X} (0xA1)"
            if int(debug) >= 1:
                print(f"[DEBUG OUT] {description}: {manual.delete_step(step)[:16].hex()}")
            status = self._manual_delete_step(step, debug=debug)
            if int(debug) >= 1:
                print(f"[DEBUG] Erase reply status: {'none' if status is None else status}")
            statuses.append(status)
            if status not in (None, 0):
                return False

        after = self.list_sessions(debug=debug)
        if any(session.manual for session in after):
            return False
        if all(status == 0 for status in statuses):
            return True
        return self._device_is_responsive(debug=debug)

    def _manual_delete_step(self, step: int, debug: bool | int = 0) -> int | None:
        """Sends one Manual-mode erase step (`A1`) and returns its `D1` reply's status byte
        (0 = done), or None if no reply came."""
        self._flush_before_command(debug=debug)
        self._write_report(manual.delete_step(step), f"Manual delete step 0x{step:02X} (0xA1)")
        got = self._manual_frames(lambda frames: any(frame[0] == manual.DELETE_REPLY for frame in frames), timeout=1.0, debug=debug)
        reply = next((frame for frame in got if frame[0] == manual.DELETE_REPLY), None)
        if reply is None:
            return None
        parsed = manual.parse_delete_reply(reply)
        return parsed[1] if parsed else None

    def _erase_status(self, timeout: float = 1.0, quiet: float = 0.3) -> int | None:
        """Reads what the device sent after an erase command and returns the status byte of its
        `ED 7F [series] [user] [entry] [status] [chk]` reply (0 = done), or None if none came.

        T-089: loops for up to `timeout` seconds, or until `quiet` seconds pass with nothing
        new -- a single non-blocking empty read used to end the search immediately, which only
        worked because the caller was the fd's only reader; with the T-088 background reader
        thread, an empty poll can land in a real gap between two reports still in flight, not
        "nothing is coming". The `ED 7F` reply has no packet type in the detector, so this
        stays a raw-byte scan rather than going through `wait_for_packet()`.
        """
        status = None
        start = last = time.time()
        while time.time() - start < timeout and time.time() - last < quiet:
            raw_report = self._dequeue_report()
            if not raw_report:
                self._sleep(IDLE_READ_SLEEP)
                continue
            last = time.time()
            report = bytes(raw_report)
            i = report.find(ERASE_REPLY_MARKER)
            if (
                i >= 0
                and i + ERASE_REPLY_LENGTH <= len(report)
                and calculate_checksum_7bit(report[i:i + ERASE_REPLY_LENGTH - 1]) == report[i + ERASE_REPLY_LENGTH - 1]
            ):
                status = report[i + ERASE_REPLY_STATUS_OFFSET]
        return status
