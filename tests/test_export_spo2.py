"""Unit tests for the Contec / PO-400 .SpO2 binary format and export module."""

import os
import re
import shutil
import struct

# Also import the reference decoder to test round-trip compatibility
import sys
import tempfile
import unittest
import warnings
from datetime import datetime, timedelta
from unittest import mock

from fiedle400 import export
from fiedle400.export import (
    SPO2_CHANNEL_FLAG,
    SPO2_HEADER_SIZE,
    SPO2_INVALID_HEART_RATE,
    SPO2_INVALID_SPO2,
    SPO2_MAGIC,
    SPO2_TAG_BLE,
    SPO2_VERSION,
    build_spo2_binary,
    export_records,
    pad_records,
)
from fiedle400.protocol import SessionInfo
from fiedle400.viewer import spo2_viewer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "capture_tools"))
from decode_spo2 import parse_header, parse_samples  # noqa: E402


class TestExportSpO2(unittest.TestCase):
    def setUp(self):
        self.start_date_time = datetime(2026, 9, 30, 20, 15, 30)
        self.sample_records = [
            {"session_id": 1, "user_id": 1, "block_id": 1, "sequence": 1, "timestamp": "2026-09-30T20:15:30", "spo2": 98, "heart_rate": 72, "flags": "ok"},
            {"session_id": 1, "user_id": 1, "block_id": 1, "sequence": 2, "timestamp": "2026-09-30T20:15:31", "spo2": 97, "heart_rate": 71, "flags": "ok"},
            {"session_id": 1, "user_id": 1, "block_id": 1, "sequence": 3, "timestamp": "2026-09-30T20:15:32", "spo2": None, "heart_rate": None, "flags": "probe-out"},
            {"session_id": 1, "user_id": 1, "block_id": 1, "sequence": 4, "timestamp": "2026-09-30T20:15:33", "spo2": 99, "heart_rate": 75, "flags": "ok"},
        ]

    def test_build_spo2_binary_header_structure(self):
        data = build_spo2_binary(self.sample_records, start_date_time=self.start_date_time)
        self.assertEqual(len(data), SPO2_HEADER_SIZE + len(self.sample_records) * 2)

        # 0x0000: Magic
        magic = struct.unpack_from("<I", data, 0x0000)[0]
        self.assertEqual(magic, SPO2_MAGIC)
        self.assertEqual(magic, 0x0358)

        # 0x0004: Version
        version = struct.unpack_from("<I", data, 0x0004)[0]
        self.assertEqual(version, SPO2_VERSION)
        self.assertEqual(version, 1)

        # 0x0358: Channel flag
        flag = struct.unpack_from("<I", data, 0x0358)[0]
        self.assertEqual(flag, SPO2_CHANNEL_FLAG)

        # 0x0360: BLE tag
        tag = data[0x0360:0x0366]
        self.assertEqual(tag, SPO2_TAG_BLE)

        # 0x0420: Datetime block
        year, month, day, hour, minute, second, count = struct.unpack_from("<7I", data, 0x0420)
        self.assertEqual(year, 2026)
        self.assertEqual(month, 9)
        self.assertEqual(day, 30)
        self.assertEqual(hour, 20)
        self.assertEqual(minute, 15)
        self.assertEqual(second, 30)
        self.assertEqual(count, 4)

    def test_build_spo2_binary_payload_and_sentinels(self):
        data = build_spo2_binary(self.sample_records, start_date_time=self.start_date_time)
        payload = data[SPO2_HEADER_SIZE:]

        # Sample 1: 98, 72
        self.assertEqual(payload[0], 98)
        self.assertEqual(payload[1], 72)

        # Sample 2: 97, 71
        self.assertEqual(payload[2], 97)
        self.assertEqual(payload[3], 71)

        # Sample 3: None, None -> Sentinels 127 (0x7F) and 255 (0xFF)
        self.assertEqual(payload[4], SPO2_INVALID_SPO2)
        self.assertEqual(payload[4], 127)
        self.assertEqual(payload[5], SPO2_INVALID_HEART_RATE)
        self.assertEqual(payload[5], 255)

        # Sample 4: 99, 75
        self.assertEqual(payload[6], 99)
        self.assertEqual(payload[7], 75)

    def test_mixed_channel_validity_synchronizes_to_sentinel_pair(self):
        """T-004: OSCAR's probe-out check is `o2 == 0x7f AND pr == 0xff` (SPO2_FORMAT.md
        §5.2) -- it never treats one channel as probe-out on its own. A record where only
        one channel is invalid (spo2 decoded but heart_rate missing/out-of-range, or the
        reverse) must still write the sentinel pair for BOTH bytes, never a mixed pair
        that OSCAR would import as a literal value on the "valid" channel.
        """
        mixed_records = [
            # SpO2 decoded fine, heart rate missing (e.g. no prior fallback yet).
            {"session_id": 1, "user_id": 1, "block_id": 1, "sequence": 1, "timestamp": "2026-09-30T20:15:30", "spo2": 98, "heart_rate": None, "flags": "ok"},
            # Heart rate decoded fine, SpO2 out of physiological range.
            {"session_id": 1, "user_id": 1, "block_id": 1, "sequence": 2, "timestamp": "2026-09-30T20:15:31", "spo2": 0, "heart_rate": 72, "flags": "ok"},
        ]
        data = build_spo2_binary(mixed_records, start_date_time=self.start_date_time)
        payload = data[SPO2_HEADER_SIZE:]

        # Sample 1: spo2 valid, heart_rate None -> both bytes sentinel.
        self.assertEqual(payload[0], SPO2_INVALID_SPO2)
        self.assertEqual(payload[1], SPO2_INVALID_HEART_RATE)

        # Sample 2: heart_rate valid, spo2 out of range -> both bytes sentinel.
        self.assertEqual(payload[2], SPO2_INVALID_SPO2)
        self.assertEqual(payload[3], SPO2_INVALID_HEART_RATE)

    def test_round_trip_with_decode_spo2(self):
        """Verify that files written by build_spo2_binary are 100% decoded by decode_spo2.py."""
        data = build_spo2_binary(self.sample_records, start_date_time=self.start_date_time)

        meta = parse_header(data)
        self.assertEqual(meta["magic"], "0x00000358")
        self.assertEqual(meta["version"], 1)
        self.assertEqual(meta["start_time"], self.start_date_time)
        self.assertEqual(meta["sample_count"], 4)

        decoded_samples = parse_samples(data, meta["start_time"], header_count=meta["sample_count"])
        self.assertEqual(len(decoded_samples), 4)

        # Sample 1
        self.assertEqual(decoded_samples[0]["spo2"], 98)
        self.assertEqual(decoded_samples[0]["heart_rate"], 72)
        self.assertEqual(decoded_samples[0]["status"], "ok")

        # Sample 2
        self.assertEqual(decoded_samples[1]["spo2"], 97)
        self.assertEqual(decoded_samples[1]["heart_rate"], 71)
        self.assertEqual(decoded_samples[1]["status"], "ok")

        # Sample 3 (probe-out)
        self.assertIsNone(decoded_samples[2]["spo2"])
        self.assertIsNone(decoded_samples[2]["heart_rate"])
        self.assertEqual(decoded_samples[2]["status"], "probe-out")

        # Sample 4
        self.assertEqual(decoded_samples[3]["spo2"], 99)
        self.assertEqual(decoded_samples[3]["heart_rate"], 75)
        self.assertEqual(decoded_samples[3]["status"], "ok")

    def test_export_records_dispatch_spo2(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output_file = os.path.join(tmpdir, "test.spo2")
            saved_path = export_records(self.sample_records, output_filename=output_file, format="spo2")
            self.assertEqual(saved_path, os.path.abspath(output_file))
            self.assertTrue(os.path.exists(saved_path))
            self.assertEqual(os.path.getsize(saved_path), SPO2_HEADER_SIZE + 4 * 2)

    def test_export_records_dispatch_auto_detect_extension(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output_spo2 = os.path.join(tmpdir, "my_session.spo2")
            saved_spo2 = export_records(self.sample_records, output_filename=output_spo2, format="csv")
            self.assertEqual(os.path.getsize(saved_spo2), SPO2_HEADER_SIZE + 4 * 2)

            output_csv = os.path.join(tmpdir, "my_session.csv")
            saved_csv = export_records(self.sample_records, output_filename=output_csv, format="spo2")
            with open(saved_csv, encoding="utf-8") as file:
                content = file.read()
            self.assertTrue(content.startswith("session_id,user_id"))

            output_json = os.path.join(tmpdir, "my_session.json")
            saved_json = export_records(self.sample_records, output_filename=output_json, format="spo2")
            with open(saved_json, encoding="utf-8") as file:
                content = file.read()
            self.assertTrue(content.strip().startswith("["))

    def test_export_records_default_filename(self):
        original_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as temporary_directory:
            os.chdir(temporary_directory)
            try:
                saved_path = export_records(self.sample_records, output_filename=None, format="spo2")
                self.assertTrue(os.path.exists(saved_path))
                self.assertEqual(os.path.realpath(os.path.dirname(saved_path)), os.path.realpath(temporary_directory))
                self.assertTrue(os.path.basename(saved_path).startswith("fiedle400_all_sessions_"))
                self.assertTrue(saved_path.endswith(".spo2"))
            finally:
                os.chdir(original_cwd)

    def test_export_records_unsupported_format(self):
        with self.assertRaises(ValueError):
            export_records(self.sample_records, output_filename="test.xml", format="xml")



class TestMultiSessionGap(unittest.TestCase):
    """T-020: the pause between two stored sessions must not be squeezed out of the file."""

    def _record(self, timestamp, spo2=97):
        return {"timestamp": timestamp, "spo2": spo2, "heart_rate": 70, "flags": "ok"}

    def test_gap_between_sessions_is_padded_with_probe_out(self):
        # Real numbers from T-020: session 1 ends 08:40:11, session 2 starts 08:43:12 (181 s later).
        records = [self._record("2026-10-16T08:37:31"), self._record("2026-10-16T08:37:32"),
                self._record("2026-10-16T08:43:12"), self._record("2026-10-16T08:43:13")]
        data = build_spo2_binary(records)
        meta = parse_header(data)
        self.assertEqual(meta["start_time"], datetime(2026, 10, 16, 8, 37, 31))
        # 08:37:31 .. 08:43:13 inclusive = 343 s, not 4.
        self.assertEqual(meta["sample_count"], 343)
        samples = parse_samples(data, meta["start_time"], header_count=meta["sample_count"])
        self.assertEqual(len(samples), 343)
        self.assertEqual(samples[1]["spo2"], 97)
        self.assertEqual(samples[2]["status"], "probe-out")
        self.assertEqual(samples[340]["status"], "probe-out")
        self.assertEqual(samples[341]["spo2"], 97)   # 08:43:12 at its real time
        self.assertEqual(samples[342]["spo2"], 97)

    def test_continuous_session_is_unchanged(self):
        records = [self._record(f"2026-10-16T08:37:{second:02d}") for second in range(31, 41)]
        data = build_spo2_binary(records)
        self.assertEqual(parse_header(data)["sample_count"], 10)

    def test_repeated_or_missing_timestamps_follow_one_second_apart(self):
        records = [self._record("2026-10-16T08:37:31"), self._record("2026-10-16T08:37:31"),
                {"spo2": 96, "heart_rate": 70}, self._record("garbage")]
        data = build_spo2_binary(records)
        self.assertEqual(parse_header(data)["sample_count"], 4)

    def test_gap_over_twelve_hours_warns_and_is_not_padded(self):
        records = [self._record("2026-10-16T08:37:31"), self._record("2026-10-17T20:37:31"),
                self._record("2026-10-17T20:37:32")]
        with self.assertWarns(UserWarning):
            data = build_spo2_binary(records)
        meta = parse_header(data)
        # records 1, one probe-out second marking the break, records 2 and 3
        self.assertEqual(meta["sample_count"], 4)
        samples = parse_samples(data, meta["start_time"], header_count=4)
        self.assertEqual(samples[1]["status"], "probe-out")
        self.assertEqual(samples[2]["spo2"], 97)

    def test_gap_just_under_twelve_hours_is_padded(self):
        records = [self._record("2026-10-16T08:00:00"), self._record("2026-10-16T19:59:59")]
        data = build_spo2_binary(records)
        self.assertEqual(parse_header(data)["sample_count"], 12 * 3600)

    def test_empty_records(self):
        self.assertEqual(parse_header(build_spo2_binary([]))["sample_count"], 0)

    def test_clockless_elapsed_records_write_zero_date_header(self):
        records = [
            {"timestamp": "00:00:00", "spo2": 97, "heart_rate": 64, "flags": "ok"},
            {"timestamp": "00:00:01", "spo2": 96, "heart_rate": 65, "flags": "ok"},
            {"timestamp": "00:00:02", "spo2": None, "heart_rate": None, "flags": "probe-out"},
            {"timestamp": "00:00:03", "spo2": 95, "heart_rate": 66, "flags": "ok"},
        ]
        data = build_spo2_binary(records)
        header_fields = struct.unpack_from("<7I", data, 0x0420)
        self.assertEqual(header_fields, (0, 0, 0, 0, 0, 0, 4))
        self.assertIsNone(parse_header(data)["start_time"])


class TestPadRecords(unittest.TestCase):
    """T-022: callers that read records by list index need index == second."""

    def _record(self, timestamp, spo2=97):
        return {"timestamp": timestamp, "spo2": spo2, "heart_rate": 70, "flags": "ok"}

    def test_gap_becomes_probe_out_records_with_real_timestamps(self):
        records = [self._record("2026-10-16T08:00:00"), self._record("2026-10-16T08:00:04")]
        output = pad_records(records)
        self.assertEqual(len(output), 5)
        self.assertEqual([record["flags"] for record in output], ["ok", "probe-out", "probe-out", "probe-out", "ok"])
        self.assertEqual(output[2]["timestamp"], "2026-10-16T08:00:02")
        self.assertIsNone(output[2]["spo2"])
        self.assertIs(output[4], records[1])

    def test_elapsed_gap_becomes_probe_out_records_with_elapsed_timestamps(self):
        records = [self._record("00:00:00"), self._record("00:00:04")]
        output = pad_records(records)
        self.assertEqual(len(output), 5)
        self.assertEqual([record["flags"] for record in output], ["ok", "probe-out", "probe-out", "probe-out", "ok"])
        self.assertEqual(
            [record["timestamp"] for record in output],
            ["00:00:00", "00:00:01", "00:00:02", "00:00:03", "00:00:04"],
        )
        self.assertIsNone(output[2]["spo2"])
        self.assertIs(output[4], records[1])

    def test_continuous_records_come_back_unchanged(self):
        records = [self._record(f"2026-10-16T08:00:{i:02d}") for i in range(5)]
        self.assertEqual(pad_records(records), records)
        self.assertEqual(pad_records([]), [])

class TestExportHtml(unittest.TestCase):
    def test_html_format_writes_viewer_page_with_the_records(self):
        records = [{"timestamp": "2026-10-16T08:00:00", "spo2": 97, "heart_rate": 70, "flags": "ok"}]
        with tempfile.TemporaryDirectory() as directory:
            path = export_records(records, format="html", output_directory=directory)
            self.assertTrue(path.endswith(".html"))
            with open(path, encoding="utf-8") as file:
                html = file.read()
            self.assertIn('id="spo2-data"', html)
            self.assertIn("2026-10-16T08:00:00", html)
            # the extension also picks the format
            path2 = export_records(records, os.path.join(directory, "x.html"), format="csv")
            with open(path2, encoding="utf-8") as file:
                self.assertIn('id="spo2-data"', file.read())


REVIEW_START = datetime(2026, 11, 1, 22, 0, 0)


def _records_at(start, count, spo2=95, heart_rate=60):
    return [{"timestamp": (start + timedelta(seconds=second)).isoformat(), "spo2": spo2,
             "heart_rate": heart_rate, "flags": "ok"} for second in range(count)]


class _TempDirectory(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.directory)


class Finding01ViewerStatsOnLongRecordings(unittest.TestCase):
    def test_stats_does_not_spread_every_reading_into_one_call(self):
        page = spo2_viewer.build_viewer_html(_records_at(REVIEW_START, 3))
        self.assertNotIn("Math.min.apply", page)
        self.assertNotIn("Math.max.apply", page)


class Finding02FillersAfterAnUnpaddedBreak(unittest.TestCase):
    def test_fillers_carry_their_real_time(self):
        first = _records_at(REVIEW_START, 10)
        # A 2-day break (not padded), then two records 5 s apart: one filler between them.
        later_start = REVIEW_START + timedelta(days=2)
        second = _records_at(later_start, 1) + _records_at(later_start + timedelta(seconds=5), 1)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            padded = export.pad_records(first + second)
        fillers = [record for record in padded[11:] if record["spo2"] is None and record["flags"] == "probe-out"]
        self.assertEqual(len(fillers), 4)
        self.assertEqual(fillers[0]["timestamp"], (later_start + timedelta(seconds=1)).isoformat())


class Finding03SessionOrder(unittest.TestCase):
    def sessions(self):
        return [SessionInfo(session_id=1, user_id=1, record_count=60, timestamp=datetime(2026, 11, 1, 22, 0)),
                SessionInfo(session_id=2, user_id=1, record_count=60, timestamp=datetime(2026, 11, 2, 22, 0)),
                SessionInfo(session_id=3, user_id=1, record_count=60, timestamp=datetime(2026, 11, 3, 22, 0))]

    def test_picked_sessions_are_joined_oldest_first(self):
        from fiedle400 import wizard

        picked = self.sessions()
        download_order = []
        fake_engine = mock.MagicMock(protocol="po400", download_warnings=[])

        def fake_download(session, debug=0, on_progress=None, cancel_check=None):
            download_order.append(session.session_id)
            return _records_at(session.timestamp, 2)

        fake_engine.download_session.side_effect = fake_download
        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: mock.MagicMock(),
            engine_factory=lambda device, background_reader=True: fake_engine,
            snapshot_function=lambda _backend: (),
        )
        with tempfile.TemporaryDirectory() as directory:
            outcome = controller.download_sessions(
                [picked[2], picked[0]], os.path.join(directory, "ordered.csv")
            )
        self.assertTrue(outcome.ok)
        self.assertEqual(download_order, [1, 3])

    def test_a_record_earlier_than_the_one_before_is_a_warning(self):
        later = _records_at(REVIEW_START + timedelta(hours=3), 5)
        earlier = _records_at(REVIEW_START, 5)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            export.build_spo2_binary(later + earlier)
        self.assertTrue(any("earlier" in str(warning.message) for warning in caught))


class Finding05NoEmptyFileOnError(_TempDirectory):
    def test_html_export_keeps_the_old_file_when_building_fails(self):
        path = os.path.join(self.directory, "night.html")
        with open(path, "w", encoding="utf-8") as old:
            old.write("old page")
        with mock.patch.object(spo2_viewer, "build_viewer_html", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                export.export_records(_records_at(REVIEW_START, 3), path)
        with open(path, encoding="utf-8") as kept:
            self.assertEqual(kept.read(), "old page")

    def test_json_export_keeps_the_old_file_when_building_fails(self):
        path = os.path.join(self.directory, "night.json")
        with open(path, "w", encoding="utf-8") as old:
            old.write("[]")
        records = _records_at(REVIEW_START, 2) + [{"timestamp": object()}]  # not JSON-serialisable
        with self.assertRaises(TypeError):
            export.export_records(records, path)
        with open(path, encoding="utf-8") as kept:
            self.assertEqual(kept.read(), "[]")


class Finding06SpO2FromText(unittest.TestCase):
    def test_float_text_and_nan_do_not_raise(self):
        records = [{"timestamp": REVIEW_START.isoformat(), "spo2": "97.0", "heart_rate": "61.0"},
                   {"timestamp": (REVIEW_START + timedelta(seconds=1)).isoformat(), "spo2": float("nan"), "heart_rate": 60}]
        data = export.build_spo2_binary(records)
        payload = data[export.SPO2_HEADER_SIZE:]
        self.assertEqual(payload[:2], bytes([97, 61]))
        self.assertEqual(payload[2:4], bytes([export.SPO2_INVALID_SPO2, export.SPO2_INVALID_HEART_RATE]))


class Finding08NoDirectoryForABadFormat(_TempDirectory):
    def test_a_bad_format_creates_nothing(self):
        target = os.path.join(self.directory, "new", "night")
        with self.assertRaises(ValueError):
            export.export_records(_records_at(REVIEW_START, 3), target, format="xlsx")
        self.assertFalse(os.path.exists(os.path.join(self.directory, "new")))


class Finding10ViewerReusesTheSeries(unittest.TestCase):
    def test_stats_reads_the_existing_series(self):
        page = spo2_viewer.build_viewer_html(_records_at(REVIEW_START, 3))
        body = page[page.index("function stats()"):]
        body = body[:body.index("\n  }\n")]
        self.assertIn("effectiveSpo2", body)
        self.assertIn("effectivePulse", body)
        self.assertIsNone(re.search(r"records\.map", body))


if __name__ == "__main__":
    unittest.main()
