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
    """HTML markup and CSS contracts for viewer controls (interactive JS
    behaviour is tested under Node in tests/test_spo2_viewer_js.py)."""

    def setUp(self):
        self.html = spo2_viewer.build_viewer_html([])

    def test_has_a_switch_per_channel(self):
        self.assertIn('id="showSpo2"', self.html)
        self.assertIn('id="showHeartRate"', self.html)

    def test_has_print_button_and_print_stylesheet(self):
        self.assertIn('id="printButton"', self.html)
        self.assertIn("@media print", self.html)

    def test_time_below_level_has_no_input_of_its_own(self):
        # "Time below level" used to be its own independently adjustable
        # input (T-008, defaulting to 90%, before desaturation events
        # existed at all). The real SpO2 Assistant has no such separate
        # control -- "Time (min) <88%" uses the same desaturation criteria
        # level that classifies event severity (SPO2_FORMAT.md Sec7.1). Fixed
        # to match: no separate #desatLevel input any more.
        self.assertNotIn('id="desatLevel"', self.html)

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
    """T-025: the desaturation-event parameter inputs in the HTML template
    match SpO2 Assistant's bounds and carry no hardcoded value= defaults
    (initial population and live recomputation are tested under Node in
    tests/test_spo2_viewer_js.py)."""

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

    def test_custom_event_parameters_compute_events_and_seed_analysis_and_state(self):
        # A 3% SpO2 fall over 10 s (97 -> 94) and a 5 bpm pulse fall over 10 s (80 -> 75):
        # neither triggers at factory defaults (4% / 6 bpm), both trigger at custom (3% / 5 bpm).
        spo2 = [97] * 20 + [96, 96, 96, 95, 95, 95, 94, 94, 94, 94] + [97] * 20
        heart_rate = [80] * 20 + [79, 79, 78, 78, 77, 77, 76, 76, 75, 75] + [80] * 20
        records = [
            {"timestamp": f"2026-10-20T22:00:{i:02d}", "spo2": s_value, "heart_rate": hr_value, "flags": "ok"}
            for i, (s_value, hr_value) in enumerate(zip(spo2, heart_rate, strict=True))
        ]
        custom = {
            "desat_drop": 3,
            "desat_min_time": 10,
            "desat_criteria": 95,
            "pulse_drop": 5,
            "pulse_min_time": 8,
        }

        default_html = spo2_viewer.build_viewer_html(records)
        custom_html = spo2_viewer.build_viewer_html(records, event_parameters=custom)

        def extract_json(page, script_id):
            tag = f'<script id="{script_id}" type="application/json">'
            start = page.index(tag) + len(tag)
            return json.loads(page[start:page.index("</script>", start)])

        default_analysis = extract_json(default_html, "spo2-events")
        self.assertEqual(default_analysis["summary"]["total_event"], 0)
        self.assertEqual(default_analysis["pulse"]["summary"]["total_event"], 0)

        custom_analysis = extract_json(custom_html, "spo2-events")
        custom_state = extract_json(custom_html, "spo2-state")
        self.assertEqual(custom_analysis["summary"]["total_event"], 1)
        self.assertEqual(custom_analysis["summary"]["events_below_criteria"], 1)
        self.assertEqual(custom_analysis["pulse"]["summary"]["total_event"], 1)
        self.assertEqual(
            custom_analysis["parameters"],
            {"drop": 3, "min_time": 10, "max_time": 180, "criteria": 95},
        )
        self.assertEqual(
            custom_analysis["pulse"]["parameters"],
            {"drop": 5, "min_time": 8, "max_time": 180},
        )
        self.assertEqual(custom_state["parameters"], custom_analysis["parameters"])
        self.assertEqual(custom_state["pulse_parameters"], custom_analysis["pulse"]["parameters"])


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

    def test_pulse_events_and_summary_are_injected(self):
        def make_record(i, heart_rate):
            return {"timestamp": f"2026-10-20T22:{i // 60:02d}:{i % 60:02d}", "spo2": 97, "heart_rate": heart_rate, "flags": "ok"}
        heart_rate = [80] * 30 + [80 - (6 * k + 9) // 10 for k in range(1, 11)] + [80] * 30
        pulse = self._analysis([make_record(i, heart_rate_value) for i, heart_rate_value in enumerate(heart_rate)])["pulse"]
        self.assertEqual(len(pulse["events"]), 1)
        self.assertEqual((pulse["events"][0]["from_percent"], pulse["events"][0]["to_percent"]), (80, 74))
        self.assertEqual(pulse["summary"]["total_event"], 1)
        self.assertEqual(pulse["summary"]["average_event_duration_seconds"], 10.0)


class TestViewerEventBandLegendMarkup(unittest.TestCase):
    """P076 HTML legend markup (band drawing order and toggle gating are tested
    under Node in tests/test_spo2_viewer_js.py)."""

    def setUp(self):
        self.html = spo2_viewer.build_viewer_html([])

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

    def test_title_and_heading_use_escaped_device_id_or_default(self):
        self.assertIn("<title>fiedle400 recording</title>", self.html)
        self.assertIn('<h1>ID: <input type="text" id="deviceIdInput" value="" placeholder="fiedle400 recording" aria-label="Device ID"><span id="deviceIdStatic">fiedle400 recording</span></h1>', self.html)
        self.assertNotRegex(self.html, r'id="deviceIdInput"[^>]*\bmaxlength=')

        named_html = spo2_viewer.build_viewer_html([], device_id=' Alice <1> & "Co" — Ümlaut ')
        self.assertIn("<title>Recording - Alice &lt;1&gt; &amp; &quot;Co&quot; — Ümlaut</title>", named_html)
        self.assertIn(
            'id="deviceIdInput" value="Alice &lt;1&gt; &amp; &quot;Co&quot; — Ümlaut" placeholder="fiedle400 recording"',
            named_html,
        )
        self.assertIn('<span id="deviceIdStatic">Alice &lt;1&gt; &amp; &quot;Co&quot; — Ümlaut</span>', named_html)

    def test_action_bar_state_badge_and_spo2_state_block(self):
        self.assertIn('<div class="actionBar">', self.html)
        self.assertIn('id="saveEditedButton"', self.html)
        self.assertIn('id="saveReportButton"', self.html)
        self.assertIn('id="printButton"', self.html)
        self.assertLess(self.html.index('<div class="actionBar">'), self.html.index('<div id="legend">'))
        self.assertIn('<span id="stateBadge" class="stateBadge">Report (read-only)</span>', self.html)
        self.assertIn("@page { size: landscape; margin: 10mm; }", self.html)

        named_html = spo2_viewer.build_viewer_html([], device_id="</script><script>x")
        tag = '<script id="spo2-state" type="application/json">'
        start = named_html.index(tag) + len(tag)
        end = named_html.index("</script>", start)
        raw_state = named_html[start:end]
        self.assertNotIn("</script", raw_state.lower())
        state = json.loads(raw_state)
        self.assertEqual(state["version"], 1)
        self.assertEqual(state["state"], "original")
        self.assertFalse(state["frozen"])
        self.assertEqual(state["device_id"], "</script><script>x")
        self.assertEqual(state["comment"], "")
        self.assertEqual(state["parameters"], {"drop": 4, "min_time": 10, "max_time": 180, "criteria": 88})
        self.assertEqual(state["pulse_parameters"], {"drop": 6, "min_time": 8, "max_time": 180})
        self.assertEqual(
            state["show"],
            {"spo2": True, "heart_rate": True, "desaturation_events": True, "pulse_events": True},
        )
        self.assertEqual(state["excluded_ranges"], [])

    def test_comment_section_markup_and_css(self):
        self.assertIn('<div id="commentSection">', self.html)
        self.assertLess(
            self.html.index('<div id="frozenParametersSummary"></div>'),
            self.html.index('<div id="commentSection">'),
        )
        self.assertIn('<label for="commentInput">Comment</label>', self.html)
        self.assertIn(
            '<textarea id="commentInput" placeholder="Add notes about this recording..."></textarea>',
            self.html,
        )
        self.assertIn('<div id="commentStatic" class="emptyComment">None</div>', self.html)
        self.assertIn("#commentSection {", self.html)
        self.assertIn("#commentInput {", self.html)
        self.assertIn("min-height: 13.5em;", self.html)
        self.assertIn("#commentStatic {", self.html)
        self.assertIn("#commentStatic.emptyComment { color: #888; font-style: italic; }", self.html)
        self.assertIn("body.frozen #commentInput { display: none !important; }", self.html)
        self.assertIn("body.frozen #commentStatic { display: block; }", self.html)
        self.assertIn("#commentStatic { display: block !important; border: 1px solid #999; min-height: 13.5em; }", self.html)

    def test_excluded_controls_bar_css_and_pulse_analysis_label(self):
        self.assertIn('<span id="excludedLegendItem"><span class="dotHatched"></span>Excluded</span>', self.html)
        self.assertIn('<button id="excludeModeButton" type="button" aria-pressed="false">Exclude</button>', self.html)
        self.assertIn('<div id="excludedBar">', self.html)
        self.assertLess(self.html.index('<div id="chartWrapper">'), self.html.index('<div id="excludedBar">'))
        self.assertLess(self.html.index('<div id="excludedBar">'), self.html.index('<table id="stats"></table>'))
        self.assertIn('<span id="excludedEmpty">None</span>', self.html)
        self.assertIn('<span id="excludedChips"></span>', self.html)
        self.assertIn('<button id="clearExcludedButton" type="button">Clear all</button>', self.html)
        self.assertIn(".dotHatched {", self.html)
        self.assertIn("body.frozen #excludeModeButton, body.frozen .chipRemove, body.frozen #clearExcludedButton { display: none !important; }", self.html)
        self.assertIn(".dot, .dotHatched { -webkit-print-color-adjust: exact; print-color-adjust: exact; }", self.html)
        self.assertIn("'Pulse-rate analysis'", self.html)


if __name__ == "__main__":
    unittest.main()
