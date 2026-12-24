"""`--from` and `--to`, and the first line of the digest, seen through the entry point.

`digest`, `report` and `save` take the same options, so what they accept is read from `digest --json`, and what they
refuse is tried with all three.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import session_kit as sessions  # noqa: E402

NOW = "2026-12-22T12:00:00"
NOW_TEXT = NOW + "-05:00"
COMMANDS = (("digest",), ("digest", "--json"), ("report",), ("save",))
WIDE_DIGITS = "".join(chr(0xFF10 + int(digit)) for digit in "2026")  # digits to `\d` and int(), but refused
MALFORMED = (
    "", "yesterday", "2026-12", "2026-12-1", "20261201", "2026-12-01T", "2026-12-01T10", "2026-12-01T1000",
    "2026-12-01T10:00:00", "2026-12-01T10:00Z", "2026-12-01T10:00-05:00", "2026-12-01 10:00", "2026-12-01t10:00",
    "2026-12-01\n", " 2026-12-01", "2026-W50-1", "2026-02-30", "2026-13-01", "2026-12-01T24:00", "2026-12-01T10:60",
    WIDE_DIGITS + "-12-01",
)


class AcceptedRangeTest(sessions.SessionCase):
    def assert_spans(self, cases, at=NOW):
        for options, wanted in cases.items():
            with self.subTest(options):
                self.assertEqual(self.span(*options, at=at), wanted)

    def test_a_date_covers_its_whole_day_at_either_end(self):
        self.assert_spans({
            ("--from", "2026-12-01", "--to", "2026-12-15"): ("2026-12-01T00:00:00-05:00", "2026-12-16T00:00:00-05:00"),
            ("--from", "2026-12-15", "--to", "2026-12-15"): ("2026-12-15T00:00:00-05:00", "2026-12-16T00:00:00-05:00"),
            ("--from", "2025-12-31", "--to", "2025-12-31"): ("2025-12-31T00:00:00-05:00", "2026-01-01T00:00:00-05:00"),
        })

    def test_a_time_is_taken_as_given_and_mixes_with_a_date(self):
        start, end = "2026-12-01T09:30", "2026-12-15T17:00"
        self.assert_spans({
            ("--from", start, "--to", end): (start + ":00-05:00", end + ":00-05:00"),
            ("--from", "2026-12-01", "--to", end): ("2026-12-01T00:00:00-05:00", end + ":00-05:00"),
            ("--from", start, "--to", "2026-12-15"): (start + ":00-05:00", "2026-12-16T00:00:00-05:00"),
        })

    def test_a_day_on_which_the_clock_changes_is_covered_from_midnight_to_midnight(self):
        self.assert_spans({
            ("--from", "2026-03-08", "--to", "2026-03-08"): ("2026-03-08T00:00:00-05:00", "2026-03-09T00:00:00-04:00"),
            ("--from", "2026-11-01", "--to", "2026-11-01"): ("2026-11-01T00:00:00-04:00", "2026-11-02T00:00:00-05:00"),
        })

    def test_the_end_is_now_when_it_is_left_out_or_lies_in_the_future(self):
        start = "2026-12-01T00:00:00-05:00"
        ends = ("2026-12-22", "2026-12-22T12:01", "2026-12-31", "9999-12-31")
        cases = {("--from", "2026-12-01", "--to", end): (start, NOW_TEXT) for end in ends}
        self.assert_spans({("--from", "2026-12-01"): (start, NOW_TEXT), **cases})

    def test_one_line_says_that_an_end_later_than_today_was_cut_and_none_is_printed_for_another_end(self):
        for end, lines in (("2026-12-23", 1), ("2026-12-22", 0), ("2026-12-22T12:01", 0), ("2026-12-15", 0)):
            with self.subTest(end=end):
                # A transcript older than the start, so that the reach bound has nothing to say.
                self.add_session("sess-old", sessions.said("2026-11-02T10:00:00-05:00", "Work"),
                                 changed="2026-11-02T10:00:00-05:00")

                done = self.run_well("digest", "--from", "2026-12-01", "--to", end, at=NOW)

                self.assertEqual(done.stderr.count(b"\n"), lines, done.stderr)
                self.assertTrue(lines == 0 or done.stderr.startswith(b"worklog: "), done.stderr)

    def test_the_file_is_named_by_the_ends_as_given_or_by_today_for_an_end_that_is_now(self):
        cases = {
            ("--from", "2026-12-01", "--to", "2026-12-15"): "2026-12-01--2026-12-15.md",
            ("--from", "2026-12-01T09:30", "--to", "2026-12-15T17:00"): "2026-12-01T0930--2026-12-15T1700.md",
            ("--from", "2026-12-18", "--to", "2026-12-18"): "2026-12-18--2026-12-18.md",
            ("--from", "2026-12-01"): "2026-12-01--2026-12-22.md",
            ("--from", "2026-12-01", "--to", "2026-12-31"): "2026-12-01--2026-12-22.md",
            ("--from", "2026-12-01", "--to", "2026-12-31T08:00"): "2026-12-01--2026-12-22.md",
        }
        for options, name in cases.items():
            with self.subTest(options):
                document = self.digest(*options, at=NOW)

                self.assertEqual((document["report_path"], document["report_exists"]),
                                 (os.path.join(self.reports, name), False))


class RefusedRangeTest(sessions.SessionCase):
    def assert_refused(self, options, pattern):
        for command in COMMANDS:
            with self.subTest(command=command, options=options):
                done = self.run_entry(*command, *options, at=NOW, stdin=sessions.REPORT_TEXT.encode("utf-8"))

                self.assertEqual((done.returncode, done.stdout), (2, b""), done.stderr[-400:])
                self.assertRegex(done.stderr.decode("utf-8"), pattern)
                self.assertEqual((self.report_names(), self.model.calls()), ([], []))

    def test_an_end_at_or_before_the_start_and_a_future_start_are_refused_in_one_line(self):
        cases = (
            ("--from", "2026-12-14T10:00", "--to", "2026-12-14T10:00"),
            ("--from", "2026-12-15", "--to", "2026-12-14"),
            ("--from", "2026-12-15T10:00", "--to", "2026-12-14T10:00"),
            ("--from", "2026-12-23"), ("--from", "2026-12-23", "--to", "2026-12-31"),
            ("--from", "2026-12-22T12:01"), ("--from", "2026-12-22T12:00"),
        )
        for options in cases:
            self.assert_refused(options, r"\Aworklog: [^\n]+\n\Z")

    def test_an_end_without_a_start_is_a_usage_error_that_names_the_missing_option(self):
        self.assert_refused(("--to", "2026-12-15"), r"--from")

    def test_text_in_another_form_or_a_date_that_does_not_exist_is_a_usage_error(self):
        for text in MALFORMED:
            with self.subTest(text):
                done = self.run_entry("digest", "--from=" + text, at=NOW)

                self.assertEqual((done.returncode, done.stdout), (2, b""))
                self.assertRegex(done.stderr.decode("utf-8"), r"argument --from\b")

        done = self.run_entry("digest", "--from", "2026-12-01", "--to", "2026-12-1", at=NOW)
        self.assertEqual((done.returncode, done.stdout), (2, b""))
        self.assertRegex(done.stderr.decode("utf-8"), r"argument --to\b")


class SaveRangeTest(sessions.SessionCase):
    OPTIONS = ("--from", "2026-12-01", "--to", "2026-12-15")
    NAME = "2026-12-01--2026-12-15.md"

    def save(self, *options, text=b"- New text\n"):
        return self.run_entry("save", *options, at=NOW, stdin=text)

    def test_an_existing_range_report_is_replaced_only_with_force(self):
        self.add_report(self.NAME, "- Edited by hand\n")
        path = os.path.join(self.reports, self.NAME)

        refused = self.save(*self.OPTIONS)

        self.assertEqual((refused.returncode, refused.stdout), (1, b""), refused.stderr[-400:])
        self.assertRegex(refused.stderr.decode("utf-8"), r"\Aworklog: [^\n]*--force[^\n]*\n\Z")
        self.assertIn(path, refused.stderr.decode("utf-8"))
        self.assertEqual(self.report_text(self.NAME), "- Edited by hand\n")

        forced = self.save(*self.OPTIONS, "--force")

        self.assertEqual((forced.returncode, forced.stdout.decode("utf-8")), (0, path + "\n"))
        self.assertIn("- New text\n", self.report_text(self.NAME))

    def test_text_that_is_no_report_is_refused_with_only_that_line(self):
        for options in ((), self.OPTIONS):
            with self.subTest(options):
                done = self.save(*options, text=b"")

                self.assertEqual((done.returncode, done.stdout), (1, b""))
                self.assertEqual(done.stderr, b"worklog: there is no report text\n")
                self.assertEqual(self.report_names(), [])


class DigestHeadingTest(sessions.SessionCase):
    def heading(self, *options, at=NOW):
        return self.run_well("digest", *options, at=at).stdout.decode("utf-8").splitlines()[0]

    def test_a_week_from_friday_1700_to_friday_1700_keeps_its_heading_also_when_the_clock_changes(self):
        for start, end in (("2026-12-11", "2026-12-18"), ("2026-03-06", "2026-03-13"), ("2026-10-30", "2026-11-06")):
            with self.subTest(end):
                self.assertEqual(
                    self.heading("--from", start + "T17:00", "--to", end + "T17:00"),
                    "Work digest for the week closing Friday {1} ({0} 17:00 to {1} 17:00)".format(start, end))

    def test_any_other_span_names_both_of_its_ends(self):
        cases = {
            ("--from", "2026-12-04T17:00", "--to", "2026-12-18T17:00"): "2026-12-04 17:00 to 2026-12-18 17:00",
            ("--from", "2026-12-10T17:00", "--to", "2026-12-17T17:00"): "2026-12-10 17:00 to 2026-12-17 17:00",
            ("--from", "2026-12-11T16:00", "--to", "2026-12-18T16:00"): "2026-12-11 16:00 to 2026-12-18 16:00",
            ("--from", "2026-12-01", "--to", "2026-12-15"): "2026-12-01 00:00 to 2026-12-16 00:00",
            (): "2026-12-04 17:00 to 2026-12-19 12:00",
        }
        for options, ends in cases.items():
            with self.subTest(options):
                heading = self.heading(*options, at=NOW if options else "2026-12-19T12:00:00")

                self.assertTrue(heading.startswith("Work digest for " + ends), heading)


if __name__ == "__main__":
    unittest.main()
