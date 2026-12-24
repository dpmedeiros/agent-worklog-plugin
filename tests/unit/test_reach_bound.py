"""The reach bound: how far back the transcripts on disk go, and what a range that starts earlier says.

How the bound is written inside the sentence, and the words for "there are no transcripts at all", are not pinned.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import session_kit as sessions  # noqa: E402
from session_kit import said  # noqa: E402

NOW = "2026-12-22T12:00:00"
BOUND = "2026-12-03T08:30:00-05:00"
WORKED = "2026-12-10T10:00:00-05:00"
SENTENCE = (r"Transcripts before [^\n]*2026-12-03[^\n]* may have been deleted, "
            r"so this report may be incomplete before then\b[^\n]*")
BEFORE_THE_BOUND = ("--from", "2026-12-01", "--to", "2026-12-15")
EMPTY_RANGE = ("--from", "2026-12-01", "--to", "2026-12-02")


class ReachBoundCase(sessions.SessionCase):
    def add_transcripts(self):
        """Work on December 10, and an older scratch transcript that sets the bound but is never reported."""
        self.add_session("sess-work", said(WORKED, "Tidy the loader"), changed=WORKED)
        self.add_session("sess-scratch", said(BOUND, "Try something"), changed=BOUND, project="-tmp-demo")

    def warning(self, done):
        """The sentence on stderr: its only line, without the prefix."""
        self.assertRegex(done.stderr.decode("utf-8"), r"\Aworklog: [^\n]+\n\Z")
        return done.stderr.decode("utf-8")[len("worklog: "):-1]


class OldestAvailableTest(ReachBoundCase):
    def test_it_is_the_oldest_change_of_any_transcript_whatever_the_span(self):
        self.add_transcripts()

        for options in ((), BEFORE_THE_BOUND, ("--from", "2026-12-20")):
            with self.subTest(options):
                self.assertEqual(self.digest(*options, at=NOW)["oldest_available"], BOUND)

    def test_it_is_null_without_transcripts(self):
        self.assertIsNone(self.digest(at=NOW)["oldest_available"])


class WarningTest(ReachBoundCase):
    def test_a_range_that_starts_before_the_bound_says_so_on_stderr_and_under_the_heading(self):
        self.add_transcripts()

        done = self.run_well("digest", *BEFORE_THE_BOUND, at=NOW)

        sentence = self.warning(done)
        self.assertRegex(sentence, r"\A" + SENTENCE + r"\Z")
        lines = [line for line in done.stdout.decode("utf-8").splitlines() if line]
        self.assertTrue(lines[0].startswith("Work digest for "), lines[0])
        self.assertEqual(lines[1], sentence)
        self.assertIn("    - Tidy the loader", lines)

    def test_a_range_that_starts_at_the_bound_says_nothing_and_a_minute_earlier_it_does(self):
        self.add_transcripts()
        for start, is_warned in (("2026-12-03T08:30", False), ("2026-12-03T08:29", True)):
            with self.subTest(start):
                done = self.run_well("digest", "--from", start, at=NOW)

                self.assertEqual("may have been deleted" in done.stdout.decode("utf-8"), is_warned)
                self.assertEqual(bool(done.stderr), is_warned, done.stderr)

    def test_a_preview_and_a_scheduled_report_say_nothing_though_they_start_before_the_bound(self):
        self.add_session("sess-work", said(WORKED, "Tidy the loader"), changed=WORKED)

        preview = self.run_well("digest", at="2026-12-19T12:00:00")
        scheduled = self.run_well("weekly", at="2026-12-18T17:05:00")

        self.assertIn(b"Tidy the loader", preview.stdout)
        self.assertNotIn("deleted", preview.stdout.decode("utf-8") + preview.stderr.decode("utf-8"))
        self.assertEqual(scheduled.stderr, b"")
        self.assertEqual(self.report_text("2026-12-18.md"), sessions.REPORT_TEXT)


class ReportFileTest(ReachBoundCase):
    def test_the_program_puts_the_sentence_above_the_text_of_the_model(self):
        self.add_transcripts()

        sentence = self.warning(self.run_well("report", *BEFORE_THE_BOUND, at=NOW))

        text = self.report_text("2026-12-01--2026-12-15.md")
        self.assertRegex(sentence, SENTENCE)
        self.assertEqual(text.splitlines()[0], sentence)
        self.assertTrue(text.endswith(sessions.REPORT_TEXT), text)
        self.assertEqual(text.count("may have been deleted"), 1)
        self.assertEqual(len(self.model.calls()), 1)

    def test_a_saved_range_report_begins_with_the_sentence_once_also_when_the_text_already_has_it(self):
        self.add_transcripts()
        name = "2026-12-01--2026-12-15.md"

        self.run_well("save", *BEFORE_THE_BOUND, at=NOW, stdin=sessions.REPORT_TEXT.encode("utf-8"))
        saved = self.report_text(name)
        self.run_well("save", *BEFORE_THE_BOUND, "--force", at=NOW, stdin=saved.encode("utf-8"))

        self.assertRegex(saved.splitlines()[0], r"\A" + SENTENCE + r"\Z")
        self.assertTrue(saved.endswith(sessions.REPORT_TEXT), saved)
        self.assertEqual(self.report_text(name), saved)

    def test_a_range_without_work_gets_the_sentence_and_the_no_work_text_without_a_model(self):
        self.add_transcripts()

        sentence = self.warning(self.run_well("report", *EMPTY_RANGE, at=NOW))

        text = self.report_text("2026-12-01--2026-12-02.md")
        self.assertRegex(sentence, SENTENCE)
        self.assertEqual(text.splitlines()[0], sentence)
        self.assertIn("No work sessions", text)
        self.assertEqual(self.model.calls(), [])

    def test_without_any_transcript_the_sentence_says_that_none_were_found(self):
        sentence = self.warning(self.run_well("report", *EMPTY_RANGE, at=NOW))

        text = self.report_text("2026-12-01--2026-12-02.md")
        self.assertRegex(sentence, r"(?i)\b(?:no|none)\b.*\bfound\b")
        self.assertNotIn("may have been deleted", text)
        self.assertEqual(text.splitlines()[0], sentence)
        self.assertIn("No work sessions", text)
        self.assertEqual(self.model.calls(), [])


if __name__ == "__main__":
    unittest.main()
