"""T-115: the export, viewer, recording and config review findings (numbers as in the ticket).

#7 and #9 are closed without a change (see the ticket's Execution Notes).
"""

import json
import os
import re
import shutil
import tempfile
import types
import unittest
import warnings
from datetime import datetime, timedelta
from unittest import mock

from fiedle400 import cli, export, recording, spo2_viewer
from fiedle400.protocol import SessionInfo

START = datetime(2026, 11, 1, 22, 0, 0)


def records_at(start, count, spo2=95, heart_rate=60):
    return [{"timestamp": (start + timedelta(seconds=second)).isoformat(), "spo2": spo2,
             "heart_rate": heart_rate, "flags": "ok"} for second in range(count)]


class TempDirectory(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.directory)


class Finding01ViewerStatsOnLongRecordings(unittest.TestCase):
    def test_stats_does_not_spread_every_reading_into_one_call(self):
        page = spo2_viewer.build_viewer_html(records_at(START, 3))
        self.assertNotIn("Math.min.apply", page)
        self.assertNotIn("Math.max.apply", page)


class Finding02FillersAfterAnUnpaddedBreak(unittest.TestCase):
    def test_fillers_carry_their_real_time(self):
        first = records_at(START, 10)
        # A 2-day break (not padded), then two records 5 s apart: one filler between them.
        later_start = START + timedelta(days=2)
        second = records_at(later_start, 1) + records_at(later_start + timedelta(seconds=5), 1)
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
            return records_at(session.timestamp, 2)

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
        later = records_at(START + timedelta(hours=3), 5)
        earlier = records_at(START, 5)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            export.build_spo2_binary(later + earlier)
        self.assertTrue(any("earlier" in str(warning.message) for warning in caught))


class Finding04CsvWithByteOrderMark(TempDirectory):
    def test_an_excel_csv_is_read(self):
        path = os.path.join(self.directory, "excel.csv")
        with open(path, "w", encoding="utf-8-sig", newline="") as csv_file:
            csv_file.write("timestamp,spo2,heart_rate\n2026-11-01T22:00:00,95,60\n")
        start, records = recording.read_csv_file(path)
        self.assertEqual(start, START)
        self.assertEqual(len(records), 1)


class Finding05NoEmptyFileOnError(TempDirectory):
    def test_html_export_keeps_the_old_file_when_building_fails(self):
        path = os.path.join(self.directory, "night.html")
        with open(path, "w", encoding="utf-8") as old:
            old.write("old page")
        with mock.patch.object(spo2_viewer, "build_viewer_html", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                export.export_records(records_at(START, 3), path)
        with open(path, encoding="utf-8") as kept:
            self.assertEqual(kept.read(), "old page")

    def test_json_export_keeps_the_old_file_when_building_fails(self):
        path = os.path.join(self.directory, "night.json")
        with open(path, "w", encoding="utf-8") as old:
            old.write("[]")
        records = records_at(START, 2) + [{"timestamp": object()}]  # not JSON-serialisable
        with self.assertRaises(TypeError):
            export.export_records(records, path)
        with open(path, encoding="utf-8") as kept:
            self.assertEqual(kept.read(), "[]")

    def test_view_convert_keeps_the_old_page_when_building_fails(self):
        source = os.path.join(self.directory, "night.json")
        with open(source, "w", encoding="utf-8") as recording_file:
            json.dump(records_at(START, 3), recording_file)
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


class Finding06SpO2FromText(unittest.TestCase):
    def test_float_text_and_nan_do_not_raise(self):
        records = [{"timestamp": START.isoformat(), "spo2": "97.0", "heart_rate": "61.0"},
                   {"timestamp": (START + timedelta(seconds=1)).isoformat(), "spo2": float("nan"), "heart_rate": 60}]
        data = export.build_spo2_binary(records)
        payload = data[export.SPO2_HEADER_SIZE:]
        self.assertEqual(payload[:2], bytes([97, 61]))
        self.assertEqual(payload[2:4], bytes([export.SPO2_INVALID_SPO2, export.SPO2_INVALID_HEART_RATE]))


class Finding08NoDirectoryForABadFormat(TempDirectory):
    def test_a_bad_format_creates_nothing(self):
        target = os.path.join(self.directory, "new", "night")
        with self.assertRaises(ValueError):
            export.export_records(records_at(START, 3), target, format="xlsx")
        self.assertFalse(os.path.exists(os.path.join(self.directory, "new")))


class Finding10ViewerReusesTheSeries(unittest.TestCase):
    def test_stats_reads_the_existing_series(self):
        page = spo2_viewer.build_viewer_html(records_at(START, 3))
        body = page[page.index("function stats()"):]
        body = body[:body.index("\n  }\n")]
        self.assertIn("spo2Series", body)
        self.assertIn("pulseSeries", body)
        self.assertIsNone(re.search(r"records\.map", body))


if __name__ == "__main__":
    unittest.main()
