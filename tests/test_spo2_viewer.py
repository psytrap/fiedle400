"""The self-contained HTML .spo2 viewer (T-005): one bundled template, the
specific recording's records injected as inline JSON at build time."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fiedle400.viewer import spo2_viewer  # noqa: E402


class TestBuildViewerHtml(unittest.TestCase):
    def test_injects_records_as_parseable_json(self):
        records = [
            {"timestamp": "2026-10-19T10:00:00", "spo2": 98, "heart_rate": 65, "flags": "ok"},
            {"timestamp": "2026-10-19T10:00:01", "spo2": None, "heart_rate": None, "flags": "probe-out"},
        ]
        html = spo2_viewer.build_viewer_html(records)
        self.assertIn('id="spo2-data"', html)

        start = html.index('<script id="spo2-data" type="application/json">') + len(
            '<script id="spo2-data" type="application/json">'
        )
        end = html.index("</script>", start)
        payload = json.loads(html[start:end])

        self.assertEqual(len(payload), 2)
        self.assertEqual(payload[0]["spo2"], 98)
        self.assertEqual(payload[0]["heart_rate"], 65)
        self.assertIsNone(payload[1]["spo2"])

    def test_drops_fields_the_template_does_not_use(self):
        records = [{"timestamp": "t", "spo2": 1, "heart_rate": 2, "flags": "ok", "session_id": 99, "block_id": 3}]
        html = spo2_viewer.build_viewer_html(records)
        self.assertNotIn("session_id", html)
        self.assertNotIn("block_id", html)

    def test_escapes_less_than_so_script_tag_cannot_be_closed_early(self):
        # No real field contains "</script>", but the escaping must hold even if one did.
        # Escaping just the leading "<" is sufficient: the browser's HTML parser only
        # recognizes a closing tag starting with a literal "<", so "\u003c/script>" is inert.
        records = [{"timestamp": "</script><script>evil()</script>", "spo2": 1, "heart_rate": 1, "flags": "ok"}]
        html = spo2_viewer.build_viewer_html(records)
        start = html.index('<script id="spo2-data" type="application/json">') + len(
            '<script id="spo2-data" type="application/json">'
        )
        end = html.index("</script>", start)
        data_blob = html[start:end]
        self.assertNotIn("</script", data_blob.lower())
        self.assertIn("\\u003c/script>\\u003cscript>evil()\\u003c/script>", data_blob)

    def test_empty_recording_still_produces_valid_html(self):
        html = spo2_viewer.build_viewer_html([])
        self.assertIn("<html>", html)
        start = html.index('<script id="spo2-data" type="application/json">') + len(
            '<script id="spo2-data" type="application/json">'
        )
        end = html.index("</script>", start)
        self.assertEqual(json.loads(html[start:end]), [])


class TestViewerControls(unittest.TestCase):
    """Markup the T-008 controls rely on. The behaviour itself needs a browser,
    which CI does not have; these only pin that the controls and the print
    stylesheet are in the generated page (checked by hand in a real browser)."""

    def setUp(self):
        self.html = spo2_viewer.build_viewer_html([])

    def test_has_a_switch_per_channel(self):
        self.assertIn('id="showSpo2"', self.html)
        self.assertIn('id="showHeartRate"', self.html)

    def test_has_print_button_and_print_stylesheet(self):
        self.assertIn('id="printButton"', self.html)
        self.assertIn("window.print()", self.html)
        self.assertIn("@media print", self.html)

    def test_time_below_level_has_no_input_of_its_own(self):
        # "Time below level" used to be its own independently adjustable
        # input (T-008, defaulting to 90%, before desaturation events
        # existed at all). The real SpO2 Assistant has no such separate
        # control -- "Time (min) <88%" uses the same desaturation criteria
        # level that classifies event severity (SPO2_FORMAT.md Sec7.1). Fixed
        # to match: no separate #desatLevel input any more.
        self.assertNotIn('id="desatLevel"', self.html)

    def test_time_below_level_uses_the_criteria_level(self):
        self.assertIn("analysis.parameters.criteria", self.html)

    def test_probe_out_and_time_below_read_the_shared_summary_not_their_own_count(self):
        # T-044: "No-signal / probe-out" and "Time below <criteria>%" used to be computed
        # inline in stats() by filtering spo2Vals (null/undefined only), disagreeing with
        # artifact_percent/time_below_criteria_seconds already computed by summarizeEvents a few
        # lines above -- a raw 0 or any numeric sentinel counted as valid in one and not
        # the other. Both rows must now read the shared summary values.
        self.assertIn("summary.artifact_percent", self.html)
        self.assertIn("summary.time_below_criteria_seconds", self.html)
        self.assertNotIn("spo2Vals.filter", self.html)

    def test_page_loads_nothing_from_the_network(self):
        for needle in ("http://", "https://", "src=\"//"):
            self.assertNotIn(needle, self.html)


class TestViewerDesaturationEvents(unittest.TestCase):
    """T-018: events are computed in Python and injected next to the records."""

    def _analysis(self, html):
        tag = '<script id="spo2-events" type="application/json">'
        start = html.index(tag) + len(tag)
        return json.loads(html[start:html.index("</script>", start)])

    def test_events_and_summary_are_injected(self):
        spo2 = [97] * 30 + [96, 96, 96, 95, 95, 95, 94, 94, 94, 93, 93, 93] + [95, 97] * 5
        records = [{"timestamp": f"t{i}", "spo2": value, "heart_rate": 70, "flags": "ok"} for i, value in enumerate(spo2)]
        analysis = self._analysis(spo2_viewer.build_viewer_html(records))
        self.assertEqual(len(analysis["events"]), 1)
        self.assertEqual(analysis["summary"]["total_event"], 1)
        self.assertEqual(analysis["parameters"]["drop"], 4)

    def test_empty_recording_has_an_analysis_block(self):
        analysis = self._analysis(spo2_viewer.build_viewer_html([]))
        self.assertEqual(analysis["events"], [])

    def test_basal_spo2_is_no_longer_labelled_as_an_estimate(self):
        # T-031 decoded the program's rule, which is the one desaturation.py uses.
        html = spo2_viewer.build_viewer_html([])
        self.assertIn("'Basal SpO2'", html)
        self.assertNotIn("estimate", html)


class TestViewerAcrossSessionGap(unittest.TestCase):
    """T-022: two stored sessions with a real pause between them must not give a false
    event across the pause, in the chart data or in the statistics."""

    def _two_sessions(self):
        def make_record(timestamp, spo2):
            return {"timestamp": timestamp, "spo2": spo2, "heart_rate": 70, "flags": "ok"}
        first_series = [98] * 30 + [98, 98, 98, 98, 97, 97, 97, 97]
        second_series = [96, 96, 95, 95, 95, 94, 94] + [97] * 30
        records = [make_record(f"2026-10-16T08:37:{31 + i:02d}" if i < 29 else f"2026-10-16T08:38:{i - 29:02d}", value)
                for i, value in enumerate(first_series)]
        records += [make_record(f"2026-10-16T08:41:{10 + i:02d}" if i < 50 else f"2026-10-16T08:42:{i - 50:02d}", value)
                 for i, value in enumerate(second_series)]
        return records

    def _blocks(self, html):
        output = []
        for tag in ('<script id="spo2-data" type="application/json">',
                    '<script id="spo2-events" type="application/json">'):
            start = html.index(tag) + len(tag)
            output.append(json.loads(html[start:html.index("</script>", start)]))
        return output

    def test_no_false_event_across_the_pause(self):
        from fiedle400 import desaturation
        records = self._two_sessions()
        # What the viewer used to see: the sessions side by side, an event across the join.
        self.assertEqual(len(desaturation.detect_events([record["spo2"] for record in records])), 1)
        data, analysis = self._blocks(spo2_viewer.build_viewer_html(records))
        self.assertEqual(analysis["events"], [])
        self.assertEqual(analysis["summary"]["total_event"], 0)

    def test_chart_data_has_one_entry_per_elapsed_second(self):
        data, _ = self._blocks(spo2_viewer.build_viewer_html(self._two_sessions()))
        # 08:37:31 .. 08:41:46 inclusive is 256 s; the pause is probe-out.
        self.assertEqual(len(data), 256)
        self.assertEqual(data[40]["flags"], "probe-out")
        self.assertIsNone(data[40]["spo2"])


class TestViewerConfigurableEventParameters(unittest.TestCase):
    """T-025: the desaturation-event parameters (drop %, min duration, criteria
    level) are adjustable inputs in the page, pre-filled from the same values
    desaturation.py used to compute the page's initial `analysis` block -- not
    hardcoded separately, which would let the two drift apart. The actual
    live-recompute behaviour (detectEvents/summarizeEvents, a JS port of
    desaturation.py) needs a browser and was verified by hand against the T-019
    probe recording: drop=3 -> 8 events, min_time=8 -> 9 events, both an
    exact match to the real SpO2 Assistant numbers from that ticket."""

    def setUp(self):
        self.html = spo2_viewer.build_viewer_html([])

    def test_has_an_input_per_parameter(self):
        self.assertIn('id="dropPercent"', self.html)
        self.assertIn('id="minimumTime"', self.html)
        self.assertIn('id="criteriaLevel"', self.html)

    def test_ranges_match_the_real_spo2_assistant_dialog(self):
        self.assertIn('id="dropPercent" min="1" max="20"', self.html)
        self.assertIn('id="minimumTime" min="1" max="180"', self.html)
        self.assertIn('id="criteriaLevel" min="1" max="99"', self.html)

    def test_defaults_are_not_hardcoded_separately_from_desaturation_py(self):
        # No value="..." on these inputs in the template itself -- they're set
        # from analysis.parameters in JS, so desaturation.py's constants stay the one
        # source of truth for the page's initial numbers.
        for input_id in ("dropPercent", "minimumTime", "criteriaLevel"):
            self.assertNotRegex(self.html, rf'id="{input_id}"[^>]*value=')
        self.assertIn("document.getElementById('dropPercent').value = analysis.parameters.drop", self.html)
        self.assertIn("document.getElementById('minimumTime').value = analysis.parameters.min_time", self.html)
        self.assertIn("document.getElementById('criteriaLevel').value = analysis.parameters.criteria", self.html)

    def test_inputs_recompute_on_change(self):
        self.assertIn("addEventListener('input', recomputeEvents)", self.html)


class TestViewerPulseRateEvents(unittest.TestCase):
    """T-030: the pulse-rate event parameters are live inputs, pre-filled from desaturation.py,
    and the page carries the Python-computed pulse events and summary. The JS port is
    checked against Python in tests/test_desaturation_js_parity.py."""

    def setUp(self):
        self.html = spo2_viewer.build_viewer_html([])

    def _analysis(self, records):
        return TestViewerAcrossSessionGap()._blocks(spo2_viewer.build_viewer_html(records))[1]

    def test_has_an_input_per_pulse_parameter(self):
        self.assertIn('id="pulseDropBpm"', self.html)
        self.assertIn('id="pulseMinimumTime"', self.html)

    def test_inputs_are_live_and_no_longer_marked_dummy(self):
        self.assertNotRegex(self.html, r'id="pulseDropBpm"[^>]*\bdisabled\b')
        self.assertNotRegex(self.html, r'id="pulseMinimumTime"[^>]*\bdisabled\b')
        self.assertNotIn("dummy", self.html.lower())
        self.assertNotIn("not functional", self.html.lower())
        self.assertNotIn("T-030", self.html)
        self.assertNotIn("decoded, not shown yet", self.html)

    def test_ranges_match_the_real_spo2_assistant_dialog(self):
        self.assertIn('id="pulseDropBpm" min="2" max="20"', self.html)
        self.assertIn('id="pulseMinimumTime" min="1" max="180"', self.html)

    def test_defaults_come_from_desaturation_py_not_the_template(self):
        from fiedle400 import desaturation
        for input_id in ("pulseDropBpm", "pulseMinimumTime"):
            self.assertNotRegex(self.html, rf'id="{input_id}"[^>]*value=')
        self.assertIn("document.getElementById('pulseDropBpm').value = analysis.pulse.parameters.drop", self.html)
        self.assertIn("document.getElementById('pulseMinimumTime').value = analysis.pulse.parameters.min_time", self.html)
        parameters = self._analysis([])["pulse"]["parameters"]
        self.assertEqual(
            parameters,
            {
                "drop": desaturation.PULSE_DROP,
                "min_time": desaturation.PULSE_MIN_TIME,
                "max_time": desaturation.MAX_TIME,
            },
        )
        self.assertEqual((parameters["drop"], parameters["min_time"], parameters["max_time"]), (6, 8, 180))  # the real program's defaults

    def test_pulse_stats_row_uses_pulse_max_time(self):
        from fiedle400 import desaturation
        parameters = self._analysis([])["pulse"]["parameters"]
        self.assertEqual(parameters["max_time"], desaturation.MAX_TIME)
        self.assertIn("parameters: { drop: drop, min_time: minTime, max_time: EVENT_MAX_TIME }", self.html)
        self.assertIn("pulseParameters.min_time + '-' + pulseParameters.max_time + ' s)'", self.html)
        self.assertNotIn("pulseParameters.min_time + '-' + analysis.parameters.max_time", self.html)

    def test_inputs_recompute_on_change(self):
        self.assertIn("addEventListener('input', recomputePulse)", self.html)

    def test_pulse_events_and_summary_are_injected(self):
        def make_record(i, heart_rate):
            return {"timestamp": f"2026-10-20T22:{i // 60:02d}:{i % 60:02d}", "spo2": 97, "heart_rate": heart_rate, "flags": "ok"}
        heart_rate = [80] * 30 + [80 - (6 * k + 9) // 10 for k in range(1, 11)] + [80] * 30
        pulse = self._analysis([make_record(i, heart_rate_value) for i, heart_rate_value in enumerate(heart_rate)])["pulse"]
        self.assertEqual(len(pulse["events"]), 1)
        self.assertEqual((pulse["events"][0]["from_percent"], pulse["events"][0]["to_percent"]), (80, 74))
        self.assertEqual(pulse["summary"]["total_event"], 1)
        self.assertEqual(pulse["summary"]["average_event_duration_seconds"], 10.0)

    def test_drawn_and_listed(self):
        self.assertIn("analysis.pulse.events.forEach", self.html)
        self.assertIn("'Pulse-rate events'", self.html)


class TestViewerNoSignalAndEventBandToggles(unittest.TestCase):
    """P067 (grey no-signal bands) and P076 (independent event-band legend toggles)."""

    def setUp(self):
        self.html = spo2_viewer.build_viewer_html([])

    def test_grey_no_signal_bands_drawn_before_event_bands_and_series(self):
        grey_pos = self.html.index("context.fillStyle = 'rgba(160,160,160,0.22)'")
        red_pos = self.html.index("context.fillStyle = 'rgba(197,48,48,0.18)'")
        amber_pos = self.html.index("context.fillStyle = 'rgba(214,158,46,0.28)'")
        series_pos = self.html.index("if (show.spo2) drawSeries('spo2'")
        self.assertLess(grey_pos, red_pos)
        self.assertLess(red_pos, amber_pos)
        self.assertLess(amber_pos, series_pos)
        self.assertIn(
            "spo2Value === null || spo2Value === undefined || spo2Value < 1 || spo2Value > 100",
            self.html,
        )
        self.assertIn("Math.max(2, gapEnd - gapStart)", self.html)
        self.assertIn("Math.max(2, trailingEnd - trailingStart)", self.html)
        self.assertIn("'No-signal / probe-out'", self.html)

    def test_event_band_legend_checkboxes_and_swatches(self):
        self.assertIn(
            '<input type="checkbox" id="showDesaturationEvents" checked>'
            '<span class="dot" style="background:rgba(197,48,48,0.45)"></span>Desaturation events',
            self.html,
        )
        self.assertIn(
            '<input type="checkbox" id="showPulseEvents" checked>'
            '<span class="dot" style="background:rgba(214,158,46,0.55)"></span>Pulse-rate events',
            self.html,
        )

    def test_event_band_visibility_gating_and_listeners(self):
        self.assertIn(
            "var show = { spo2: true, heart_rate: true, desaturation_events: true, pulse_events: true };",
            self.html,
        )
        self.assertIn("if (show.spo2 && show.desaturation_events)", self.html)
        self.assertIn("if (show.heart_rate && show.pulse_events)", self.html)
        self.assertIn("document.getElementById('showDesaturationEvents').addEventListener('change'", self.html)
        self.assertIn("show.desaturation_events = changeEvent.target.checked; render();", self.html)
        self.assertIn("document.getElementById('showPulseEvents').addEventListener('change'", self.html)
        self.assertIn("show.pulse_events = changeEvent.target.checked; render();", self.html)


if __name__ == "__main__":
    unittest.main()
