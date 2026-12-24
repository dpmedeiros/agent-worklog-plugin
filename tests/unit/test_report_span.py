"""Where a scheduled report and a preview start and end.

The scheduled span is seen in the digest the model gets: one session holds a prompt on each side of both ends. The
preview span is printed by `digest --json`. While the report of the latest close is missing, a preview starts where that
report starts, on every day until the next close.
"""

import os
import re
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract_kit as kit  # noqa: E402
import session_kit as sessions  # noqa: E402
from session_kit import said  # noqa: E402

REPORTED = "2026-12-18.md"
AT_THE_SLOT, SATURDAY = "2026-12-18T17:05:00", "2026-12-19T12:00:00"
RETRIES = ("2026-12-19T10:00:00", "2026-12-21T09:00:00", "2026-12-22T09:00:00", "2026-12-25T16:59:59")
CLOSE = "2026-12-18T17:00:00-05:00"
ONE_WEEK, TWO_WEEKS = "2026-12-11T17:00:00-05:00", "2026-12-04T17:00:00-05:00"
NO_MARKS = (
    "2026-12-10.md", "2026-12-12.md", "2026-12-11.draft.md", "2026-12-11.digest.md", "2026-12-11--2026-12-12.md",
    "2026-12-11.md.bak", "2026-12-11", "2026-12-25.md", "2026-13-11.md", "2026-02-30.md", "notes.md",
)
RANGE_ADVICE = re.compile(r"--from (\S+) --to (\d{4}-\d{2}-\d{2}T\d{2}:\d{2})")


def a_second_after(text):
    return text.replace(":00-", ":01-")


class SpanCase(sessions.SessionCase):
    def add_session_around(self, start, end):
        """One session with a prompt at each end of the span and one a second after each."""
        self.add_session("sess-around", said(start, "at the start"), said(a_second_after(start), "after the start"),
                         said(end, "at the end"), said(a_second_after(end), "after the end"),
                         changed=a_second_after(end))

    def assert_scheduled_span(self, at):
        self.assertEqual(self.scheduled_prompts(at), ["after the start", "at the end"])


class ScheduledSpanTest(SpanCase):
    def test_after_a_report_of_last_week_the_span_is_the_week_after_its_close(self):
        self.add_report("2026-12-11.md")
        self.add_session_around(ONE_WEEK, CLOSE)

        self.assert_scheduled_span(AT_THE_SLOT)

        self.assertEqual(self.report_names(), ["2026-12-11.md", REPORTED])

    def test_a_retry_covers_the_same_span_until_the_next_close(self):
        self.add_report("2026-12-11.md")
        self.add_session_around(ONE_WEEK, CLOSE)
        for at in RETRIES:
            with self.subTest(at):
                self.assert_scheduled_span(at)
                os.remove(os.path.join(self.reports, REPORTED))

    def test_without_a_report_in_the_last_14_days_the_span_is_14_days(self):
        self.add_session_around(TWO_WEEKS, CLOSE)
        for mark in (None, "2026-12-04.md", "2026-11-27.md", "2025-12-19.md"):
            with self.subTest(newest_report=mark):
                shutil.rmtree(self.reports, ignore_errors=True)
                if mark:
                    self.add_report(mark)

                self.assert_scheduled_span(AT_THE_SLOT)

    def test_the_newest_of_several_reports_is_the_mark(self):
        for mark in ("2026-12-04.md", "2026-12-11.md", "2026-11-27.md"):
            self.add_report(mark)
        self.add_session_around(ONE_WEEK, CLOSE)

        self.assert_scheduled_span(AT_THE_SLOT)

    def test_14_days_are_counted_in_local_dates_when_the_clock_changes_in_between(self):
        cases = {
            "daylight saving starts": ("2026-02-27T17:00:00-05:00", "2026-03-13T17:00:00-04:00", "2026-03-13T17:05:00"),
            "daylight saving ends": ("2026-10-23T17:00:00-04:00", "2026-11-06T17:00:00-05:00", "2026-11-06T17:05:00"),
        }
        for name, (start, end, at) in cases.items():
            with self.subTest(name):
                self.add_session_around(start, end)

                self.assert_scheduled_span(at)


class PreviewSpanTest(SpanCase):
    def test_a_preview_starts_where_the_next_scheduled_report_starts_and_ends_now(self):
        cases = {
            "last Friday is reported": ("2026-12-22T12:00:00", ["2026-12-11.md", REPORTED], CLOSE),
            "last Friday is missing": (SATURDAY, ["2026-12-11.md"], ONE_WEEK),
            "two weeks are missing": (SATURDAY, ["2026-12-04.md"], TWO_WEEKS),
            "three weeks are missing": (SATURDAY, ["2026-11-27.md"], TWO_WEEKS),
            "no report at all": (SATURDAY, [], TWO_WEEKS),
            "no report at all, after the last retry": ("2026-12-24T12:00:00", [], TWO_WEEKS),
            "three weeks, just before the next close": ("2026-12-25T16:59:59", ["2026-11-27.md"], TWO_WEEKS),
            "the moment the week closes": ("2026-12-18T17:00:00", ["2026-11-27.md"], TWO_WEEKS),
        }
        for name, (at, marks, start) in cases.items():
            with self.subTest(name):
                shutil.rmtree(self.reports, ignore_errors=True)
                for mark in marks:
                    self.add_report(mark)

                self.assertEqual(self.span(at=at), (start, at + "-05:00"))

    def test_the_start_keeps_17_00_local_time_when_the_clock_changes_after_it(self):
        cases = {
            "14 days, daylight saving starts": ("2026-03-14T12:00:00", None, "2026-02-27T17:00:00-05:00", "-04:00"),
            "one week, daylight saving starts": ("2026-03-14T12:00:00", "2026-03-06.md", "2026-03-06T17:00:00-05:00",
                                                 "-04:00"),
            "14 days, daylight saving ends": ("2026-11-07T12:00:00", None, "2026-10-23T17:00:00-04:00", "-05:00"),
            "one week, daylight saving ends": ("2026-11-07T12:00:00", "2026-10-30.md", "2026-10-30T17:00:00-04:00",
                                               "-05:00"),
        }
        for name, (at, mark, start, offset) in cases.items():
            with self.subTest(name):
                shutil.rmtree(self.reports, ignore_errors=True)
                if mark:
                    self.add_report(mark)

                self.assertEqual(self.span(at=at), (start, at + offset))

    def test_only_a_file_named_for_a_friday_before_the_close_is_a_mark(self):
        for name in NO_MARKS:
            with self.subTest(name):
                shutil.rmtree(self.reports, ignore_errors=True)
                self.add_report(name)

                self.assertEqual(self.span(at=SATURDAY)[0], TWO_WEEKS)

    def test_a_preview_names_the_draft_of_the_week_that_is_open_and_says_whether_it_exists(self):
        draft = os.path.join(self.reports, "2026-12-25.draft.md")
        self.add_report(REPORTED)
        self.add_report("2026-12-25.md")

        document = self.digest(at=SATURDAY)
        self.assertEqual((document["report_path"], document["report_exists"]), (draft, False))

        self.add_report(os.path.basename(draft))
        self.assertIs(self.digest(at=SATURDAY)["report_exists"], True)


class ReportedFridayTest(SpanCase):
    """When a Friday counts as reported: for the scheduled run, and for the start of a preview."""

    FORMS = ("a symlink to a file", "a dangling symlink", "a symlink to a directory", "a directory",
             "a name in other case")

    def plant(self, form, friday):
        """Make the form of a report for the Friday the only one; returns whether the Friday then counts as reported."""
        for directory in (self.worklog_home, os.path.join(self.root, "elsewhere")):
            shutil.rmtree(directory, ignore_errors=True)
        name = os.path.join(self.reports, friday + ".md")
        elsewhere = os.path.join(self.root, "elsewhere", friday + ".md")
        if form == "a name in other case":
            self.add_report(friday + ".MD")
            return os.path.isfile(name)  # so on a file system that ignores case, and on no other
        os.makedirs(self.reports, exist_ok=True)
        if form == "a symlink to a file":
            kit.write_text(elsewhere, "- Kept elsewhere\n")
        elif form == "a symlink to a directory":
            os.makedirs(elsewhere)
        if form == "a directory":
            os.mkdir(name)
        else:
            os.symlink(elsewhere, name)
        return form == "a symlink to a file"

    def test_an_earlier_friday_is_a_mark_only_when_its_report_opens_as_a_file(self):
        for form in self.FORMS:
            with self.subTest(form):
                is_reported = self.plant(form, "2026-12-11")

                self.assertEqual(self.span(at=SATURDAY)[0], ONE_WEEK if is_reported else TWO_WEEKS)

    def test_last_week_of_the_digest_says_so_by_the_same_rule(self):
        for form in self.FORMS + ("a file", "nothing"):
            with self.subTest(form):
                if form in self.FORMS:
                    is_reported = self.plant(form, "2026-12-18")
                else:
                    shutil.rmtree(self.worklog_home, ignore_errors=True)
                    is_reported = form == "a file"
                if form == "a file":
                    self.add_report("2026-12-18.md")
                for options in ((), ("--from", "2026-12-01", "--to", "2026-12-15")):
                    document = self.digest(*options, at=SATURDAY)

                    self.assertIn("last_week", document)
                    self.assertIs(document["last_week"]["report_exists"], is_reported, options)

    def test_the_preview_and_the_scheduled_run_agree_whether_the_last_friday_is_reported(self):
        self.add_session("sess-work", said("2026-12-14T10:00:00-05:00", "Tidy the loader"), changed=CLOSE)
        for form in self.FORMS:
            with self.subTest(form):
                is_reported = self.plant(form, "2026-12-18")
                before = len(self.model.calls())

                self.assertEqual(self.span(at=SATURDAY)[0], CLOSE if is_reported else TWO_WEEKS)
                if form in ("a symlink to a directory", "a directory"):
                    continue  # with a directory in the way the job only logs a line, which no test here pins
                self.run_well("weekly", at=SATURDAY)

                self.assertEqual(len(self.model.calls()) - before, 0 if is_reported else 1)
                self.assertEqual(self.span(at=SATURDAY)[0], CLOSE)


class UncoveredStretchTest(SpanCase):
    def scheduled_messages(self, mark):
        """The log and the notification of a scheduled run whose newest report is `mark`.

        PATH is one new directory, so only the fake notifier can be found."""
        tools = self.make_dir("tools-" + str(mark))
        self.use_env(PATH=tools, WORKLOG_NO_NOTIFY=None, DBUS_SESSION_BUS_ADDRESS="unix:path=" + self.root + "/no-bus")
        notifier = kit.FakeProgram(tools, "notify-send")
        shutil.rmtree(self.worklog_home, ignore_errors=True)
        if mark:
            self.add_report(mark)
        self.run_well("weekly", at=AT_THE_SLOT)
        return "\n".join(self.log_lines()), "\n".join(call["argv"][-1] for call in notifier.calls())

    def test_the_log_and_the_notification_name_the_range_that_no_report_covers(self):
        for place, text in zip(("log", "notification"), self.scheduled_messages("2026-11-27.md")):
            with self.subTest(place):
                self.assertEqual(RANGE_ADVICE.findall(text), [("2026-11-27T17:00", "2026-12-04T17:00")], text)

    def test_the_named_options_report_exactly_the_uncovered_stretch(self):
        found = RANGE_ADVICE.search(self.scheduled_messages("2026-11-27.md")[0])
        self.assertIsNotNone(found, "the log names no range")

        self.assertEqual(self.span("--from", found.group(1), "--to", found.group(2), at=AT_THE_SLOT),
                         ("2026-11-27T17:00:00-05:00", TWO_WEEKS))

    def test_nothing_is_said_when_the_reports_meet_or_there_is_no_earlier_report(self):
        for mark in ("2026-12-11.md", "2026-12-04.md", None):
            with self.subTest(newest_report=mark):
                log, notification = self.scheduled_messages(mark)

                self.assertEqual(log, "")
                self.assertEqual(notification, "The report for 2026-12-18 is ready.")


if __name__ == "__main__":
    unittest.main()
