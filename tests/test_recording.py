"""Readers for recordings on disk (recording.py) and the `view` command (T-013)."""

import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hwsim import scrub_environment  # noqa: E402

from fiedle400 import cli, export, recording  # noqa: E402
from fiedle400.viewer import spo2_viewer  # noqa: E402

RECORDS = [
    {"timestamp": "2026-10-01T22:00:00", "spo2": 97, "heart_rate": 60, "flags": None},
    {"timestamp": "2026-10-01T22:00:01", "spo2": 96, "heart_rate": 61, "flags": None},
    {"timestamp": "2026-10-01T22:00:02", "spo2": None, "heart_rate": None, "flags": "probe-out"},
    {"timestamp": "2026-10-01T22:00:03", "spo2": 95, "heart_rate": 62, "flags": None},
]

CLOCKLESS_RECORDS = [
    {"timestamp": "00:00:00", "spo2": 97, "heart_rate": 60, "flags": None},
    {"timestamp": "00:00:01", "spo2": 96, "heart_rate": 61, "flags": None},
    {"timestamp": "00:00:02", "spo2": None, "heart_rate": None, "flags": "probe-out"},
    {"timestamp": "00:00:03", "spo2": 95, "heart_rate": 62, "flags": None},
]


def _strip(records):
    return [{key: record[key] for key in ("timestamp", "spo2", "heart_rate", "flags")} for record in records]


class TestReaders(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.directory = self.temporary_directory.name

    def _write(self, name, data=b""):
        path = os.path.join(self.directory, name)
        mode = "wb" if isinstance(data, bytes) else "w"
        with open(path, mode) as file:
            file.write(data)
        return path

    def test_spo2_round_trip_including_a_probe_out_second(self):
        path = self._write("a.spo2", export.build_spo2_binary(RECORDS))
        start, records = recording.load_session_file(path)
        self.assertEqual(start, datetime(2026, 10, 1, 22, 0, 0))
        self.assertEqual(records, RECORDS)

    def test_csv_round_trip(self):
        path = export.export_records(RECORDS, os.path.join(self.directory, "a.csv"))
        start, records = recording.load_session_file(path)
        self.assertEqual(start, datetime(2026, 10, 1, 22, 0, 0))
        self.assertEqual(records, RECORDS)

    def test_json_round_trip(self):
        path = export.export_records(RECORDS, os.path.join(self.directory, "a.json"))
        start, records = recording.load_session_file(path)
        self.assertEqual(start, datetime(2026, 10, 1, 22, 0, 0))
        self.assertEqual(_strip(records), RECORDS)

    def test_clockless_spo2_csv_json_round_trip_and_viewer_html(self):
        spo2_bytes = export.build_spo2_binary(CLOCKLESS_RECORDS)
        self.assertEqual(struct.unpack_from("<7I", spo2_bytes, 0x0420), (0, 0, 0, 0, 0, 0, 4))
        spo2_path = self._write("clockless.spo2", spo2_bytes)
        csv_path = export.export_records(CLOCKLESS_RECORDS, os.path.join(self.directory, "clockless.csv"))
        json_path = export.export_records(CLOCKLESS_RECORDS, os.path.join(self.directory, "clockless.json"))

        for filepath in (spo2_path, csv_path, json_path):
            start, records = recording.load_session_file(filepath)
            self.assertIsNone(start, filepath)
            self.assertEqual(_strip(records), CLOCKLESS_RECORDS, filepath)

        html_page = spo2_viewer.build_viewer_html(CLOCKLESS_RECORDS)
        self.assertIn("00:00:00", html_page)
        self.assertIn("00:00:03", html_page)

    def test_clockless_csv_with_missing_later_timestamp_advances_one_second(self):
        csv_path = self._write("gap.csv", "timestamp,spo2,heart_rate\n00:00:00,97,60\n,96,61\n")
        start, records = recording.load_session_file(csv_path)
        self.assertIsNone(start)
        self.assertEqual([record["timestamp"] for record in records], ["00:00:00", "00:00:01"])

    def test_invalid_zero_or_nonzero_spo2_headers_raise_value_error(self):
        for bad_fields in ((0, 13, 1, 0, 0, 0, 1), (0, 0, 0, 99, 0, 0, 1)):
            header = bytearray(export.SPO2_HEADER_SIZE)
            struct.pack_into("<I", header, 0x0000, export.SPO2_MAGIC)
            struct.pack_into("<7I", header, 0x0420, *bad_fields)
            path = self._write("bad_header.spo2", bytes(header) + b"\x61\x3c")
            with self.assertRaisesRegex(ValueError, "Invalid start time"):
                recording.load_session_file(path)

    def test_missing_first_timestamp_is_an_error(self):
        path = self._write("a.json", json.dumps([{"spo2": 97, "heart_rate": 60}]))
        with self.assertRaisesRegex(ValueError, "no timestamp"):
            recording.load_session_file(path)

    def test_unknown_extension_is_an_error(self):
        path = self._write("a.txt", "x")
        with self.assertRaisesRegex(ValueError, "Unsupported file format"):
            recording.load_session_file(path)

    def test_missing_file_is_an_error(self):
        with self.assertRaises(FileNotFoundError):
            recording.load_session_file(os.path.join(self.directory, "nope.spo2"))

    def test_truncated_spo2_is_an_error(self):
        path = self._write("a.spo2", b"\x58\x03")
        with self.assertRaisesRegex(ValueError, "too small"):
            recording.load_session_file(path)

    def test_find_latest_picks_newest_and_ignores_other_extensions(self):
        old = self._write("old.csv", "x")
        new = self._write("new.json", "[]")
        other = self._write("newest.txt", "x")
        os.utime(old, (1000, 1000))
        os.utime(new, (2000, 2000))
        os.utime(other, (3000, 3000))
        self.assertEqual(recording.find_latest_session_file(self.directory), os.path.abspath(new))

    def test_find_latest_returns_none_without_recordings(self):
        self._write("notes.txt", "x")
        self.assertIsNone(recording.find_latest_session_file(self.directory))

    def test_module_imports_without_matplotlib(self):
        code = ("import sys; sys.modules['matplotlib'] = None\n"
                "import fiedle400.recording")
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                              env=dict(os.environ, PYTHONPATH=root), cwd=root)
        self.assertEqual(proc.returncode, 0, proc.stderr)


class TestViewCommand(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.directory = os.path.realpath(self.temporary_directory.name)
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        scrub_environment()
        self.record = os.path.join(self.directory, "night.spo2")
        with open(self.record, "wb") as file:
            file.write(export.build_spo2_binary(RECORDS))

    def _view(self, argv, opener_result=True):
        output = io.StringIO()
        with mock.patch("fiedle400.browser.open_in_viewer", return_value=opener_result) as opener, \
                mock.patch("fiedle400.browser.time.sleep"), \
                redirect_stdout(output), self.assertRaises(SystemExit) as caught:
            cli.main(["view"] + argv)
        return caught.exception.code, output.getvalue(), opener

    def _convert(self, argv):
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as caught:
            cli.main(["convert"] + argv)
        return caught.exception.code, output.getvalue()

    def test_default_opens_a_temporary_page_and_leaves_no_file_behind(self):
        seen = {}

        def opener(path):
            seen["path"] = path
            with open(path, encoding="utf-8") as file:
                seen["html"] = file.read()
            return True

        output = io.StringIO()
        with mock.patch("fiedle400.browser.open_in_viewer", side_effect=opener), \
                mock.patch("fiedle400.browser.time.sleep"), redirect_stdout(output), \
                self.assertRaises(SystemExit) as caught:
            cli.main(["view", self.record])
        self.assertEqual(caught.exception.code, 0)
        self.assertEqual(os.path.dirname(seen["path"]), self.directory)  # the recording's folder
        self.assertTrue(seen["path"].endswith(".html"))
        self.assertIn("2026-10-01T22:00:03", seen["html"])  # the data is in the page
        self.assertEqual(os.listdir(self.directory), ["night.spo2"])  # temp page removed

    def test_no_browser_names_the_recording(self):
        code, output, opener = self._view([self.record], opener_result=False)
        self.assertEqual(code, 0)
        opener.assert_called_once()
        self.assertIn(f"Could not open a viewer; the data is still at: {self.record}", output)
        self.assertEqual(os.listdir(self.directory), ["night.spo2"])

    def test_convert_writes_html_next_to_the_recording_without_opening(self):
        with mock.patch("fiedle400.cli.config.get_device_id", return_value="Alice"):
            code, output = self._convert([self.record])
        self.assertEqual(code, 0)
        page = os.path.join(self.directory, "night.html")
        self.assertIn(page, output)
        with open(page, encoding="utf-8") as file:
            page_text = file.read()
        self.assertIn("2026-10-01T22:00:03", page_text)
        self.assertIn('"device_id": "Alice"', page_text)

    def test_convert_with_output(self):
        target = os.path.join(self.directory, "sub", "x.html")
        os.makedirs(os.path.dirname(target))
        code, output = self._convert([self.record, "-o", target])
        self.assertEqual(code, 0)
        self.assertTrue(os.path.isfile(target))
        self.assertFalse(os.path.exists(os.path.join(self.directory, "night.html")))

    def test_convert_clockless_spo2_writes_html(self):
        clockless_spo2 = os.path.join(self.directory, "po250.spo2")
        with open(clockless_spo2, "wb") as file:
            file.write(export.build_spo2_binary(CLOCKLESS_RECORDS))
        code, output = self._convert([clockless_spo2])
        self.assertEqual(code, 0, output)
        page_path = os.path.join(self.directory, "po250.html")
        self.assertTrue(os.path.isfile(page_path))
        with open(page_path, encoding="utf-8") as file:
            page_text = file.read()
        self.assertIn("00:00:00", page_text)
        self.assertIn("00:00:03", page_text)

    def test_view_rejects_removed_convert_and_output_flags(self):
        for extra in (["--convert"], ["-o", os.path.join(self.directory, "x.html")]):
            with mock.patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit) as caught:
                cli.main(["view", self.record] + extra)
            self.assertEqual(caught.exception.code, 2, extra)

    def test_convert_without_file_uses_the_latest_in_the_current_directory(self):
        working_directory = os.getcwd()
        self.addCleanup(os.chdir, working_directory)
        os.chdir(self.directory)
        with mock.patch("fiedle400.cli.config.get_workdir", return_value=None):
            code, _ = self._convert([])
        self.assertEqual(code, 0)
        self.assertTrue(os.path.isfile(os.path.join(self.directory, "night.html")))

    def test_no_recording_found_is_one_line_error(self):
        empty = os.path.join(self.directory, "empty")
        os.makedirs(empty)
        working_directory = os.getcwd()
        self.addCleanup(os.chdir, working_directory)
        os.chdir(empty)
        with mock.patch("fiedle400.cli.config.get_workdir", return_value=None):
            code, output, opener = self._view([])
        self.assertEqual(code, 1)
        opener.assert_not_called()
        self.assertEqual(len(output.strip().splitlines()), 1)
        self.assertIn("No recording", output)

    def test_unreadable_file_is_one_line_error(self):
        bad = os.path.join(self.directory, "bad.spo2")
        with open(bad, "wb") as file:
            file.write(b"junk")
        code, output, opener = self._view([bad])
        self.assertEqual(code, 1)
        opener.assert_not_called()
        self.assertEqual(len(output.strip().splitlines()), 1)
        self.assertIn("Cannot read", output)

    def test_missing_file_is_one_line_error(self):
        code, output, opener = self._view([os.path.join(self.directory, "nope.csv")])
        self.assertEqual(code, 1)
        self.assertEqual(len(output.strip().splitlines()), 1)

    def test_an_excel_csv_with_bom_is_read(self):
        path = os.path.join(self.directory, "excel.csv")
        with open(path, "w", encoding="utf-8-sig", newline="") as csv_file:
            csv_file.write("timestamp,spo2,heart_rate\n2026-11-01T22:00:00,95,60\n")
        start, records = recording.read_csv_file(path)
        self.assertEqual(start, datetime(2026, 11, 1, 22, 0, 0))
        self.assertEqual(len(records), 1)

    def test_view_convert_keeps_the_old_page_when_building_fails(self):
        start = datetime(2026, 11, 1, 22, 0, 0)
        sample_records = [
            {"timestamp": (start + timedelta(seconds=second)).isoformat(), "spo2": 95, "heart_rate": 60, "flags": "ok"}
            for second in range(3)
        ]
        source = os.path.join(self.directory, "night.json")
        with open(source, "w", encoding="utf-8") as recording_file:
            json.dump(sample_records, recording_file)
        page = os.path.join(self.directory, "night.html")
        with open(page, "w", encoding="utf-8") as old:
            old.write("old page")
        args = types.SimpleNamespace(file=source, output=None)
        with mock.patch.object(spo2_viewer, "build_viewer_html", side_effect=RuntimeError("boom")), \
                mock.patch("builtins.print"):
            with self.assertRaises(RuntimeError):
                cli.command_convert(args)
        with open(page, encoding="utf-8") as kept:
            self.assertEqual(kept.read(), "old page")


if __name__ == "__main__":
    unittest.main()
