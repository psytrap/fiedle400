"""Tests for shared filename collision postfixing (P057) and HTML Device ID embedding (P093, P146)."""

import json
import os
import tempfile
import unittest
from datetime import datetime
from unittest import mock

from fiedle400 import export
from fiedle400.export import generate_iso_filename, get_next_available_filename
from fiedle400.protocol import SessionInfo

FIXED_NOW = datetime(2026, 12, 23, 12, 0, 0)
FIXED_TIMESTAMP = FIXED_NOW.strftime("%Y%m%d_%H%M%S")


class TestExportCollision(unittest.TestCase):
    def setUp(self):
        self.sample_records = [
            {
                "session_id": 1,
                "user_id": 1,
                "block_id": 0,
                "sequence": 0,
                "timestamp": "2026-12-23T12:00:00",
                "spo2": 97,
                "heart_rate": 64,
                "flags": "ok",
            }
        ]

    def test_same_second_export_records_appends_collision_postfix(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            with mock.patch("fiedle400.export.datetime") as mocked_datetime:
                mocked_datetime.now.return_value = FIXED_NOW
                mocked_datetime.fromisoformat.side_effect = datetime.fromisoformat

                first_path = export.export_records(
                    self.sample_records,
                    format="csv",
                    output_directory=temporary_directory,
                )
                second_path = export.export_records(
                    [{"timestamp": "2026-12-23T12:00:01", "spo2": 95, "heart_rate": 70, "flags": "ok"}],
                    format="csv",
                    output_directory=temporary_directory,
                )

            expected_first = os.path.join(
                temporary_directory, f"fiedle400_all_sessions_{FIXED_TIMESTAMP}.csv"
            )
            expected_second = os.path.join(
                temporary_directory, f"fiedle400_all_sessions_{FIXED_TIMESTAMP}_1.csv"
            )
            self.assertEqual(first_path, expected_first)
            self.assertEqual(second_path, expected_second)

            with open(first_path, encoding="utf-8") as first_file:
                self.assertIn("97,64", first_file.read())
            with open(second_path, encoding="utf-8") as second_file:
                self.assertIn("95,70", second_file.read())

    def test_export_records_html_embeds_device_id(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_path = os.path.join(temporary_directory, "report.html")
            saved_path = export.export_records(
                self.sample_records,
                output_filename=output_path,
                format="html",
                device_id="Alice",
            )
            with open(saved_path, encoding="utf-8") as report_file:
                html_text = report_file.read()

        marker = '<script id="spo2-events" type="application/json">'
        start_index = html_text.index(marker) + len(marker)
        end_index = html_text.index("</script>", start_index)
        analysis = json.loads(html_text[start_index:end_index])
        self.assertEqual(analysis.get("device_id"), "Alice")

    def test_export_records_html_omits_device_id_when_none_or_blank(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            for label, value in (("none", None), ("blank", "   ")):
                output_path = os.path.join(temporary_directory, f"report_{label}.html")
                saved_path = export.export_records(
                    self.sample_records,
                    output_filename=output_path,
                    format="html",
                    device_id=value,
                )
                with open(saved_path, encoding="utf-8") as report_file:
                    html_text = report_file.read()
                marker = '<script id="spo2-events" type="application/json">'
                start_index = html_text.index(marker) + len(marker)
                end_index = html_text.index("</script>", start_index)
                analysis = json.loads(html_text[start_index:end_index])
                self.assertNotIn("device_id", analysis)

    def test_generate_iso_filename(self):
        sessions = [
            SessionInfo(
                session_id=1,
                user_id=1,
                record_count=120,
                timestamp=datetime(2026, 9, 6, 10, 5, 16),
            ),
            SessionInfo(
                session_id=2,
                user_id=1,
                record_count=60,
                timestamp=datetime(2026, 9, 6, 10, 49, 28),
            ),
        ]
        filename = generate_iso_filename(sessions, extension=".HTML")
        self.assertEqual(filename, "fiedle400_2026-09-06T100516_2026-09-06T105028.html")

    def test_generate_iso_filename_clockless_uses_download_timestamp_and_collision_postfix(self):
        sessions = [SessionInfo(session_id=1, user_id=1, record_count=9, timestamp=None)]
        with mock.patch("fiedle400.export.datetime") as mocked_datetime:
            mocked_datetime.now.return_value = FIXED_NOW
            filename = generate_iso_filename(sessions, extension="html")
        self.assertEqual(filename, "fiedle400_download_2026-12-23T120000.html")
        with tempfile.TemporaryDirectory() as temporary_directory:
            base_path = os.path.join(temporary_directory, filename)
            with open(base_path, "w", encoding="utf-8") as output_file:
                output_file.write("0")
            first_postfix = os.path.join(temporary_directory, "fiedle400_download_2026-12-23T120000_1.html")
            self.assertEqual(get_next_available_filename(base_path), first_postfix)
            with open(first_postfix, "w", encoding="utf-8") as output_file:
                output_file.write("1")
            second_postfix = os.path.join(temporary_directory, "fiedle400_download_2026-12-23T120000_2.html")
            self.assertEqual(get_next_available_filename(base_path), second_postfix)

    def test_default_filename_for_records_clocked_and_clockless(self):
        clocked = [
            {"timestamp": "2026-09-06T10:05:16", "spo2": 97, "heart_rate": 64},
            {"timestamp": "2026-09-06T10:50:28", "spo2": 96, "heart_rate": 65},
        ]
        self.assertEqual(
            export.default_filename_for_records(clocked, extension="html"),
            "fiedle400_2026-09-06T100516_2026-09-06T105028.html",
        )
        clockless = [{"timestamp": "00:00:00", "spo2": 97, "heart_rate": 64}]

        class FixedDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return FIXED_NOW

        with mock.patch("fiedle400.export.datetime", FixedDatetime):
            self.assertEqual(
                export.default_filename_for_records(clockless, extension=".SPO2"),
                "fiedle400_download_2026-12-23T120000.spo2",
            )

    def test_get_next_available_filename(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            base_path = os.path.join(temporary_directory, "recording.spo2")
            self.assertEqual(get_next_available_filename(base_path), base_path)

            with open(base_path, "w", encoding="utf-8") as output_file:
                output_file.write("0")
            first_postfix = os.path.join(temporary_directory, "recording_1.spo2")
            self.assertEqual(get_next_available_filename(base_path), first_postfix)

            with open(first_postfix, "w", encoding="utf-8") as output_file:
                output_file.write("1")
            second_postfix = os.path.join(temporary_directory, "recording_2.spo2")
            self.assertEqual(get_next_available_filename(base_path), second_postfix)
            self.assertEqual(get_next_available_filename(first_postfix), second_postfix)

    def test_device_id_prefix_applies_to_all_export_formats_and_sanitizes(self):
        self.assertEqual(export.sanitize_filename_prefix("Alice"), "Alice")
        self.assertEqual(export.sanitize_filename_prefix(' Alice / Bob : *?"<>| '), "Alice_Bob")
        self.assertEqual(export.sanitize_filename_prefix("   ...___   "), "fiedle400")
        self.assertEqual(export.sanitize_filename_prefix(None), "fiedle400")

        sessions = [
            SessionInfo(session_id=1, user_id=1, record_count=120, timestamp=datetime(2026, 9, 6, 10, 5, 16)),
        ]
        clocked = [
            {"timestamp": "2026-09-06T10:05:16", "spo2": 97, "heart_rate": 64},
            {"timestamp": "2026-09-06T10:07:16", "spo2": 96, "heart_rate": 65},
        ]
        clockless = [{"timestamp": "00:00:00", "spo2": 97, "heart_rate": 64}]

        for ext in ("html", "spo2", "csv", "json"):
            self.assertEqual(
                generate_iso_filename(sessions, extension=ext, device_id="Alice"),
                f"Alice_2026-09-06T100516_2026-09-06T100716.{ext}",
            )
            self.assertEqual(
                export.default_filename_for_records(clocked, extension=ext, device_id="Dr. Jane / Doe"),
                f"Dr._Jane_Doe_2026-09-06T100516_2026-09-06T100716.{ext}",
            )
            self.assertEqual(
                export.default_filename_for_records(clocked, extension=ext, device_id="   "),
                f"fiedle400_2026-09-06T100516_2026-09-06T100716.{ext}",
            )

        class FixedDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return FIXED_NOW

        with mock.patch("fiedle400.export.datetime", FixedDatetime):
            self.assertEqual(
                export.default_filename_for_records(clockless, extension="html", device_id="Alice"),
                "Alice_download_2026-12-23T120000.html",
            )
            self.assertEqual(
                export.default_filename_for_records(clockless, extension="spo2", device_id="Alice"),
                "Alice_download_2026-12-23T120000.spo2",
            )
            with tempfile.TemporaryDirectory() as temporary_directory:
                for ext in ("html", "spo2", "csv", "json"):
                    saved_path = export.export_records(
                        self.sample_records,
                        format=ext,
                        output_directory=temporary_directory,
                        device_id="Alice",
                    )
                    self.assertEqual(
                        os.path.basename(saved_path),
                        f"Alice_all_sessions_{FIXED_TIMESTAMP}.{ext}",
                    )


if __name__ == "__main__":
    unittest.main()
