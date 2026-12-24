"""Regression test: decode the reference USB capture in analysis/ and synthetic pcapng end to end."""

import os
import struct
import sys
import tempfile
import unittest

TESTS_DIRECTORY = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(TESTS_DIRECTORY, "capture_tools"))
sys.path.insert(0, TESTS_DIRECTORY)

import hwsim  # noqa: E402
from decode_pcap import decode_pcap_reports, parse_pcap_file  # noqa: E402

from fiedle400.export import build_spo2_binary  # noqa: E402
from fiedle400.recording import read_spo2_file  # noqa: E402

PCAP_PATH = os.path.abspath(os.path.join(TESTS_DIRECTORY, "..", "analysis", "bum400_20260906_100516.pcap"))


def _build_pcapng_bytes(reports: list[bytes], endpoint: int = 0x81) -> bytes:
    """Wrap raw USB HID report payloads in a minimal little-endian pcapng (SHB + EPBs)."""
    # Section Header Block (type 0x0A0D0D0A, 28 bytes: header + byte-order magic + version + section_len + trailer)
    shb_body = struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1)
    shb_length = 12 + len(shb_body)
    blocks = bytearray(struct.pack("<II", 0x0A0D0D0A, shb_length) + shb_body + struct.pack("<I", shb_length))

    # Enhanced Packet Blocks (type 0x00000006) carrying a 27-byte USBPcap pseudo-header + payload
    urb_header = bytearray(27)
    urb_header[0] = 27
    urb_header[21] = endpoint
    for payload in reports:
        packet = bytes(urb_header) + payload
        padded_packet = packet + bytes((-len(packet)) % 4)
        epb_body = struct.pack("<IIIII", 0, 0, 0, len(packet), len(packet)) + padded_packet
        epb_length = 12 + len(epb_body)
        blocks += struct.pack("<II", 6, epb_length) + epb_body + struct.pack("<I", epb_length)
    return bytes(blocks)


class TestPcapDecoder(unittest.TestCase):

    def test_decode_raw_pcap_stream(self):
        reports = parse_pcap_file(PCAP_PATH)
        self.assertGreater(len(reports), 0)

        sessions, samples = decode_pcap_reports(reports)
        # The capture holds a single 0xEC session header: session 1, 243 samples, one per
        # second (T-075; analysis/bum400_20260906_100516.md frame 067 read it as 2 Hz).
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0]["session_id"], 1)
        self.assertEqual(sessions[0]["raw_samples"], 243)
        self.assertEqual(sessions[0]["record_count"], 243)
        self.assertGreater(len(samples), 0)

        # Check that valid samples (status == ok) have physiological SpO2 (30..100) and HR (25..250)
        valid_samples = [sample for sample in samples if sample["status"] == "ok"]
        self.assertGreater(len(valid_samples), 0)
        for sample in valid_samples:
            self.assertTrue(30 <= sample["spo2"] <= 100)
            self.assertTrue(25 <= sample["heart_rate"] <= 250)

    def test_pcapng_one_value_per_second_and_spo2_gap_round_trip(self):
        """Synthetic pcapng regression (T-075): 1 Hz sample count, exact SpO2/HR decode,
        and probe-out gap sentinel between two sessions in .SpO2 export."""
        session1_count = 60
        session2_count = 20
        spo2_series = [98 - (i % 5) for i in range(session1_count)]
        pulse_series = [68 + (i % 7) for i in range(session1_count)]

        header_report = hwsim.session_header(1, 1, (26, 9, 3, 7, 41, 27), session1_count, last=True)
        header_report = header_report + bytes(64 - len(header_report))
        spo2_frames = b"".join(hwsim.ed_frames(1, hwsim.encode_series(spo2_series)))
        pulse_frames = b"".join(hwsim.ed_frames(2, hwsim.encode_series(pulse_series)))
        usb_reports = [header_report] + hwsim.to_reports(spo2_frames) + hwsim.to_reports(pulse_frames)

        with tempfile.TemporaryDirectory() as temporary_directory:
            pcapng_path = os.path.join(temporary_directory, "synthetic.pcapng")
            with open(pcapng_path, "wb") as pcapng_file:
                pcapng_file.write(_build_pcapng_bytes(usb_reports))

            sessions, samples = decode_pcap_reports(parse_pcap_file(pcapng_path))
            self.assertEqual(len(sessions), 1)
            self.assertEqual(sessions[0]["raw_samples"], session1_count)
            self.assertEqual(sessions[0]["record_count"], session1_count)
            decoded_spo2 = [sample["spo2"] for sample in samples if sample.get("spo2") is not None]
            decoded_pulse = [sample["heart_rate"] for sample in samples if sample.get("heart_rate") is not None]
            self.assertEqual(decoded_spo2[:session1_count], spo2_series)
            self.assertEqual(decoded_pulse[:session1_count], pulse_series)

            # Export paired session 1 + a 5-second gap + session 2 into .SpO2 and verify readback parity
            combined = [
                {
                    "timestamp": f"2026-09-03T07:41:{27 + i:02d}" if i < 33 else f"2026-09-03T07:42:{i - 33:02d}",
                    "spo2": spo2,
                    "heart_rate": pulse,
                }
                for i, (spo2, pulse) in enumerate(zip(decoded_spo2[:session1_count], decoded_pulse[:session1_count], strict=True))
            ] + [
                {
                    "timestamp": f"2026-09-03T07:42:{32 + i:02d}",
                    "spo2": 96,
                    "heart_rate": 72,
                }
                for i in range(session2_count)
            ]
            spo2_path = os.path.join(temporary_directory, "synthetic.spo2")
            with open(spo2_path, "wb") as spo2_file:
                spo2_file.write(build_spo2_binary(combined))

            _, readback = read_spo2_file(spo2_path)
            self.assertEqual([record["spo2"] for record in readback[:session1_count]], spo2_series)
            self.assertIsNone(readback[session1_count]["spo2"])  # probe-out gap sentinel before session 2

    def test_legacy_pcap_little_endian_is_parsed(self):
        """A little-endian legacy pcap (d4 c3 b2 a1 on disk) must yield reports, not an empty list."""
        with open(PCAP_PATH, "rb") as file:
            self.assertEqual(file.read(4), b"\xd4\xc3\xb2\xa1")
        self.assertGreater(len(parse_pcap_file(PCAP_PATH)), 0)


if __name__ == "__main__":
    unittest.main()
