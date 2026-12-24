"""What the report skill reads, because it computes no date itself: `digest --dates`, and `last_week` and `first_line`
of `digest --json`."""

import json
import os
import unittest

from test_requests import MONDAY, RequestCase
from wl_acc_support import DEFAULT_TZ, DIGEST_JSON_KEYS, snapshot

FRIDAY_MORNING, FRIDAY_EVENING = "2026-12-25T09:00:00", "2026-12-25T17:05:00"
ONE_WEEK = ("--from", "2026-12-04T17:00", "--to", "2026-12-11T17:00")
DATES = ("--from", "2026-12-01", "--to", "2026-12-15")


class SkillCase(RequestCase):

    def field(self, d, name, *args, now=MONDAY):
        _span, payload = self.span(d, *args, now=now)
        self.assertIn(name, payload)
        return payload[name]

    def assert_last_week(self, d, start, end, exists, *args, now):
        self.assertEqual(self.field(d, "last_week", *args, now=now), {
            "from": start + "T17:00", "to": end + "T17:00", "report_path": os.path.join(d.reports, end + ".md"),
            "report_exists": exists})


class LastWeek(SkillCase):

    def test_it_is_the_week_that_closed_last_whatever_the_options_are(self):
        cases = {  # now, time zone -> the Fridays at which the week opened and closed
            "Friday morning, the open week is not it": (FRIDAY_MORNING, DEFAULT_TZ, "2026-12-11", "2026-12-18"),
            "one second before the close": ("2026-12-25T16:59:59", DEFAULT_TZ, "2026-12-11", "2026-12-18"),
            "at the close": ("2026-12-25T17:00:00", DEFAULT_TZ, "2026-12-18", "2026-12-25"),
            "Friday evening": (FRIDAY_EVENING, DEFAULT_TZ, "2026-12-18", "2026-12-25"),
            "Monday": (MONDAY, DEFAULT_TZ, "2026-12-11", "2026-12-18"),
            "Monday, far from UTC": (MONDAY, "Pacific/Auckland", "2026-12-11", "2026-12-18"),
            "a clock change inside": ("2026-11-09T09:00:00", DEFAULT_TZ, "2026-10-30", "2026-11-06"),
        }
        for name, (now, tz, start, end) in cases.items():
            for args in ((), ("--from", "2026-10-05", "--to", "2026-10-07")):
                with self.subTest(case=name, args=args):
                    self.assert_last_week(self.diary(tz=tz), start, end, False, *args, now=now)

    def test_its_ends_passed_back_select_exactly_the_sessions_of_that_week(self):
        d = self.diary_with_old_transcript()
        for name, at in (("at-the-opening", "2026-12-11T17:00:00"), ("first", "2026-12-11T17:00:01"),
                         ("last", "2026-12-18T17:00:00"), ("after-the-close", "2026-12-18T17:00:01")):
            d.session(name).work(at)
        week = self.field(d, "last_week", now=FRIDAY_MORNING)
        options = ("--from", week["from"], "--to", week["to"])
        span, payload = self.span(d, *options, now=FRIDAY_MORNING)
        self.assertEqual(span, ("2026-12-11T17:00:00-06:00", "2026-12-18T17:00:00-06:00"))
        self.assertEqual([session["session_id"] for session in payload["sessions"]], ["first", "last"])
        self.assertEqual(payload["first_line"], "Week of 2026-12-11 to 2026-12-18")
        self.assertEqual(d.run("digest", *options, now=FRIDAY_MORNING).stdout.splitlines()[0],
                         "Work digest for the week closing Friday 2026-12-18 (2026-12-11 17:00 to 2026-12-18 17:00)")

    def test_its_report_exists_once_the_job_has_written_it(self):
        d = self.diary("2026-12-18.md", "2026-12-25.draft.md")
        d.session("s").work("2026-12-22T10:00:00")

        def check(exists, *args):
            self.assert_last_week(d, "2026-12-18", "2026-12-25", exists, *args, now=FRIDAY_EVENING)

        check(False)
        d.model(works=False)
        self.assertEqual(d.run("weekly", now=FRIDAY_EVENING).status, 1)
        check(False)
        d.model(works=True)
        self.assertEqual(d.run("weekly", now=FRIDAY_EVENING).written(), ["2026-12-25.md"])
        check(True)
        check(True, *DATES)

        report, moved = os.path.join(d.reports, "2026-12-25.md"), os.path.join(d.w.run, "moved.md")
        os.rename(report, moved)
        os.symlink(moved, report)
        check(True)
        os.remove(moved)
        check(False)

    def test_a_report_of_it_that_the_user_saved_is_found_by_the_digest_of_its_ends(self):
        d = self.diary_with_old_transcript()
        week = self.field(d, "last_week")
        options = ("--from", week["from"], "--to", week["to"])
        self.assertFalse(self.span(d, *options)[1]["report_exists"])
        saved = d.run("save", *options, stdin="- Mine\n", now=MONDAY)
        self.assertEqual(saved.status, 0, saved.stderr)
        payload = self.span(d, *options)[1]
        self.assertEqual((payload["report_exists"], payload["report_path"]), (True, saved.stdout.strip()))
        self.assert_last_week(d, "2026-12-11", "2026-12-18", False, now=MONDAY)


class Dates(SkillCase):

    def test_they_lead_to_last_week_and_show_no_work(self):
        d = self.diary("2026-12-11.md")
        d.session("last-week", repo="alpha").prompt("Build the exporter", "2026-12-16T10:00:00")
        d.session("this-week", repo="beta", project="-work-beta").prompt("Plan the party", "2026-12-20T10:00:00")
        d.write_transcripts(MONDAY)
        before = snapshot(d.w.run)

        run = d.run("digest", "--dates", now=MONDAY)
        self.assertEqual((run.status, run.stderr), (0, ""))
        for text in ("last-week", "this-week", "exporter", "party", "alpha", "beta"):
            self.assertNotIn(text, run.stdout)
        last_week = json.loads(run.stdout)["last_week"]
        self.assertEqual(last_week, {
            "from": "2026-12-11T17:00", "to": "2026-12-18T17:00", "report_exists": False,
            "report_path": os.path.join(d.reports, "2026-12-18.md")})

        _span, payload = self.span(d, "--from", last_week["from"], "--to", last_week["to"])
        self.assertEqual([session["session_id"] for session in payload["sessions"]], ["last-week"])
        self.assert_same_tree(before, snapshot(d.w.run))


class FirstLine(SkillCase):

    def test_it_names_the_dates_of_the_span_and_opens_the_report_of_a_span_without_work(self):
        cases = {
            "preview": ((), "Period of 2026-12-18 to 2026-12-21", "2026-12-25.draft.md"),
            "one week": (ONE_WEEK, "Week of 2026-12-04 to 2026-12-11", "2026-12-04T1700--2026-12-11T1700.md"),
            "dates": (DATES, "Period of 2026-12-01 to 2026-12-15", "2026-12-01--2026-12-15.md"),
            "one date": (("--from", "2026-12-09", "--to", "2026-12-09"), "Period of 2026-12-09 to 2026-12-09",
                         "2026-12-09--2026-12-09.md"),
            "until now": (("--from", "2026-12-14"), "Period of 2026-12-14 to 2026-12-21",
                          "2026-12-14--2026-12-21.md"),
            "a minute past midnight": (("--from", "2026-12-04T17:00", "--to", "2026-12-11T00:01"),
                                       "Period of 2026-12-04 to 2026-12-11", "2026-12-04T1700--2026-12-11T0001.md"),
            "seven other days": (("--from", "2026-12-05T17:00", "--to", "2026-12-12T17:00"),
                                 "Period of 2026-12-05 to 2026-12-12", "2026-12-05T1700--2026-12-12T1700.md"),
        }
        d = self.diary_with_old_transcript("2026-12-18.md")
        for name, (args, line, file_name) in cases.items():
            with self.subTest(span=name, source="report"):
                run = d.run("report", *args, now=MONDAY)
                self.assertEqual((run.status, run.stderr, run.prompts, run.written()), (0, "", [], [file_name]))
                self.assertEqual(d.report(file_name),
                                 line + "\n\nNo work sessions were recorded in this period.\n")
            with self.subTest(span=name, source="digest"):
                self.assertEqual(self.field(d, "first_line", *args), line)

    def test_only_an_end_at_00_00_00_belongs_to_the_day_before(self):
        d = self.diary("2026-12-18.md")
        for now, last in (("2026-12-21T00:00:00", "2026-12-20"), ("2026-12-21T00:00:01", "2026-12-21")):
            with self.subTest(now=now):
                self.assertEqual(self.field(d, "first_line", now=now), "Period of 2026-12-18 to " + last)

    def test_it_is_never_the_sentence_about_deleted_transcripts(self):
        d = self.diary("2026-12-18.md")
        d.session("s").prompt("/worklog:setup", "2026-12-10T10:00:00")
        line = "Period of 2026-12-01 to 2026-12-05"
        options = ("--from", "2026-12-01", "--to", "2026-12-05")
        self.assertEqual(self.field(d, "first_line", *options), line)
        self.assertEqual(d.run("report", *options, now=MONDAY).status, 0)
        first, *others = d.report("2026-12-01--2026-12-05.md").splitlines()
        self.assertRegex(first, "^Transcripts before 2026-12-10.* may have been deleted")
        self.assertIn(line, others)

    def test_the_two_fields_are_the_only_new_ones(self):
        d = self.diary()
        for args in ((), DATES):  # also without any transcript
            with self.subTest(args=args):
                _span, payload = self.span(d, *args)
                self.assertEqual(set(payload), DIGEST_JSON_KEYS | {"first_line", "last_week"})


if __name__ == "__main__":
    unittest.main()
