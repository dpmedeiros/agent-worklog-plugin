"""The dates `digest --json` works out for the report skill: `first_line` and `last_week`.

Expected values are literals. `last_week.report_exists` is tested in `test_report_span.py`, beside the other uses of the
rule for a reported Friday.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import session_kit as sessions  # noqa: E402

NOW = "2026-12-22T12:00:00"
NO_WORK = "\n\nNo work sessions were recorded in this period.\n"
LAST_WEEKS = {  # the clock: the Fridays on which the week opens and closes, and its span with offsets
    "just before the close": ("2026-12-18T16:59:59", "2026-12-04", "2026-12-11", "-05:00", "-05:00"),
    "at the close": ("2026-12-18T17:00:00", "2026-12-11", "2026-12-18", "-05:00", "-05:00"),
    "just after the close": ("2026-12-18T17:00:01", "2026-12-11", "2026-12-18", "-05:00", "-05:00"),
    "daylight saving starts in it": ("2026-03-14T12:00:00", "2026-03-06", "2026-03-13", "-05:00", "-04:00"),
    "daylight saving ends in it": ("2026-11-07T12:00:00", "2026-10-30", "2026-11-06", "-04:00", "-05:00"),
}


class DatesCase(sessions.SessionCase):
    def field(self, name, *options, at=NOW):
        document = self.digest(*options, at=at)
        self.assertIn(name, document)
        return document[name]


class LastWeekTest(DatesCase):
    def test_it_is_the_week_that_closed_at_the_latest_friday_1700(self):
        for name, (at, opening, closing, _start, _end) in LAST_WEEKS.items():
            with self.subTest(name):
                self.assertEqual(self.field("last_week", at=at), {
                    "from": opening + "T17:00", "to": closing + "T17:00",
                    "report_path": os.path.join(self.reports, closing + ".md"), "report_exists": False})

    def test_its_ends_passed_back_as_options_give_exactly_that_week(self):
        for name, (at, opening, closing, start, end) in LAST_WEEKS.items():
            with self.subTest(name):
                week = self.field("last_week", at=at)
                options = ("--from", week["from"], "--to", week["to"])

                self.assertEqual(self.span(*options, at=at),
                                 (opening + "T17:00:00" + start, closing + "T17:00:00" + end))
                self.assertEqual(self.field("first_line", *options, at=at), "Week of %s to %s" % (opening, closing))

    def test_it_does_not_depend_on_the_options(self):
        preview = self.field("last_week")
        for options in (("--from", "2026-12-01", "--to", "2026-12-15"), ("--from", "2026-12-21"),
                        ("--from", "2026-12-04T17:00", "--to", "2026-12-11T17:00")):
            with self.subTest(options):
                self.assertEqual(self.field("last_week", *options), preview)


class FirstLineTest(DatesCase):
    def assert_first_lines(self, cases):
        for options, wanted in cases.items():
            with self.subTest(options):
                self.assertEqual(self.field("first_line", *options), wanted)

    def test_only_a_week_from_friday_1700_to_friday_1700_is_called_a_week(self):
        self.assert_first_lines({
            ("--from", "2026-12-11T17:00", "--to", "2026-12-18T17:00"): "Week of 2026-12-11 to 2026-12-18",
            ("--from", "2026-12-11T16:00", "--to", "2026-12-18T16:00"): "Period of 2026-12-11 to 2026-12-18",
            ("--from", "2026-12-10T17:00", "--to", "2026-12-17T17:00"): "Period of 2026-12-10 to 2026-12-17",
            ("--from", "2026-12-04T17:00", "--to", "2026-12-18T17:00"): "Period of 2026-12-04 to 2026-12-18",
        })

    def test_an_end_at_midnight_names_the_day_before_and_a_minute_later_its_own_day(self):
        self.assert_first_lines({
            ("--from", "2026-12-01", "--to", "2026-12-15"): "Period of 2026-12-01 to 2026-12-15",
            ("--from", "2026-12-15", "--to", "2026-12-15"): "Period of 2026-12-15 to 2026-12-15",
            ("--from", "2026-12-01", "--to", "2026-12-16T00:00"): "Period of 2026-12-01 to 2026-12-15",
            ("--from", "2026-12-01", "--to", "2026-12-16T00:01"): "Period of 2026-12-01 to 2026-12-16",
            ("--from", "2026-03-08", "--to", "2026-03-08"): "Period of 2026-03-08 to 2026-03-08",
        })

    def test_a_preview_names_its_start_and_today_unless_it_is_an_exact_week_or_ends_at_midnight(self):
        self.add_report("2026-12-11.md")
        cases = {
            "2026-12-19T12:00:00": "Period of 2026-12-11 to 2026-12-19",
            "2026-12-18T17:00:00": "Week of 2026-12-11 to 2026-12-18",
            "2026-12-20T00:00:00": "Period of 2026-12-11 to 2026-12-19",
        }
        for at, wanted in cases.items():
            with self.subTest(at):
                self.assertEqual(self.field("first_line", at=at), wanted)


class NoWorkTextTest(DatesCase):
    def test_a_report_without_work_begins_with_the_first_line_of_its_span(self):
        options = ("--from", "2026-12-01", "--to", "2026-12-15")
        cases = {
            "range": (("report",) + options, "2026-12-01--2026-12-15.md", "Period of 2026-12-01 to 2026-12-15"),
            "preview": (("report",), "2026-12-25.draft.md", "Period of 2026-12-04 to 2026-12-22"),
            "scheduled, 14 days": (("weekly",), "2026-12-18.md", "Period of 2026-12-04 to 2026-12-18"),
        }
        for name, (command, file_name, wanted) in cases.items():
            with self.subTest(name):
                if name != "scheduled, 14 days":
                    self.assertEqual(self.field("first_line", *command[1:]), wanted)

                self.run_well(*command, at=NOW)

                # A range without transcripts has the sentence about them above this text.
                self.assertTrue(self.report_text(file_name).endswith(wanted + NO_WORK), self.report_text(file_name))


if __name__ == "__main__":
    unittest.main()
