"""The scheduled report: which files are marks, which span a run covers, what follows failures and absences."""

import os
import re
import unittest

from wl_acc_diary import Diary, DiaryCase, once, tokens_in
from wl_acc_support import Step, plugin_launch, read_file, reference_launch

STRETCH = re.compile(r"--from (\d{4}-\d\d-\d\d(?:T\d\d:\d\d)?) --to (\d{4}-\d\d-\d\d(?:T\d\d:\d\d)?)")
EDITED = "- Edited by hand.\n"


class ScheduledSpan(DiaryCase):

    def test_the_week_closes_at_friday_17_00_and_not_before(self):
        d = self.diary("2026-12-11.md")
        first, last = d.session("s").work("2026-12-18T16:59:59", "2026-12-18T17:00:00")
        early = d.run("weekly", now="2026-12-18T16:59:59")
        self.assertEqual((early.status, early.prompts, early.written()), (0, [], []), "the week is still open")
        run = d.run("weekly", now="2026-12-18T17:00:00")
        self.assertEqual((run.status, run.written()), (0, ["2026-12-18.md"]))
        self.assertEqual(run.tokens, once([first, last]))

    def test_an_existing_report_is_never_rewritten_by_the_job(self):
        d = self.diary("2026-12-11.md")
        d.session("s").work("2026-12-17T10:00:00")
        d.add_report("2026-12-18.md", EDITED)
        for now in ("2026-12-18T17:05:00", "2026-12-22T09:00:00", "2026-12-25T16:59:00"):
            run = d.run("weekly", now=now)
            self.assertEqual((run.status, run.stdout, run.prompts, run.written()), (0, "", [], []))

    def test_only_a_file_named_for_a_friday_is_a_mark(self):
        """Without a mark the span starts 14 days before the close, so the older token tells what was taken for one."""
        cases = {  # planted file -> whether it moves the start from December 4 to December 11
            "2026-12-11.md": True,
            "2026-12-10.md": False, "2026-12-12.md": False,  # a Thursday and a Saturday
            "2026-12-11.draft.md": False, "2026-12-11.digest.md": False, "2026-12-11.txt": False,
            "2026-12-04--2026-12-11.md": False, "2026-12-11--2026-12-18.md": False,
            "2026-12-18.draft.md": False, "2026-12-18.digest.md": False,
            "2026-12-25.md": False,  # a Friday after the close: a clock that was set back
            "2026-13-45.md": False, "notes.md": False,
        }
        for name, is_mark in cases.items():
            with self.subTest(file=name):
                d = self.diary(name)
                older, newer = d.session("s").work("2026-12-08T10:00:00", "2026-12-15T10:00:00")
                run = d.run("weekly", now="2026-12-19T10:00:00")
                self.assertEqual((run.status, run.written()), (0, ["2026-12-18.md"]))
                self.assertEqual(run.tokens, once([newer] if is_mark else [older, newer]))

    def test_the_newest_mark_counts(self):
        d = self.diary("2026-11-27.md", "2026-12-11.md", "2026-12-04.md")
        _older, newer = d.session("s").work("2026-12-08T10:00:00", "2026-12-15T10:00:00")
        self.assertEqual(d.run("weekly", now="2026-12-18T17:05:00").tokens, once([newer]))

    def test_a_report_moved_elsewhere_behind_a_symlink_still_counts_and_a_dangling_symlink_does_not(self):
        d = self.diary("2026-12-11.md")
        s = d.session("s")
        first, second, third = (s.work(f"{date}T10:00:00") for date in ("2026-12-16", "2026-12-20", "2026-12-30"))
        self.assertEqual(d.run("weekly", now="2026-12-18T17:05:00").tokens, once(first))
        notes = os.path.join(d.w.run, "notes")
        os.mkdir(notes)

        def move_to_notes(name):
            os.rename(os.path.join(d.reports, name), os.path.join(notes, name))
            os.symlink(os.path.join(notes, name), os.path.join(d.reports, name))

        move_to_notes("2026-12-18.md")
        retry = d.run("weekly", now="2026-12-19T10:00:00")
        self.assertEqual((retry.status, retry.prompts, retry.written()), (0, [], []))
        self.assertEqual(tokens_in(d.run("digest", now="2026-12-21T09:00:00").stdout), once(second))
        following = d.run("weekly", now="2026-12-25T17:05:00")
        self.assertEqual((following.tokens, following.written()), (once(second), ["2026-12-25.md"]))
        self.assertTrue(os.path.islink(os.path.join(d.reports, "2026-12-18.md")))

        move_to_notes("2026-12-25.md")
        os.remove(os.path.join(notes, "2026-12-25.md"))
        self.assertEqual(d.run("weekly", now="2027-01-01T17:05:00").tokens, once(second + third))

    def test_every_run_of_a_week_covers_the_same_span(self):
        """A retry runs days later; what was written meanwhile waits for the next report."""
        for now in ("2026-12-19T10:00:00", "2026-12-21T09:00:00", "2026-12-22T09:00:00", "2026-12-25T16:59:59"):
            with self.subTest(now=now):
                d = self.diary("2026-12-11.md")
                tokens = d.session("s").work("2026-12-11T17:00:00", "2026-12-11T17:00:01", "2026-12-18T17:00:00",
                                             "2026-12-18T17:00:01")
                self.assertEqual(d.run("weekly", now=now).tokens, once(tokens[1:3]))

    def test_fourteen_days_are_counted_on_the_wall_clock(self):
        """17:00 local on the date 14 days before the close, also when a clock change lies between."""
        cases = {
            "no change": ("America/Chicago", "2026-12-18", "2026-12-04"),
            "clocks go back": ("America/Chicago", "2026-11-06", "2026-10-23"),  # on November 1
            "clocks go forward": ("America/Chicago", "2027-03-19", "2027-03-05"),  # on March 14
            "southern spring": ("Pacific/Auckland", "2026-10-02", "2026-09-18"),  # on September 27
        }
        for name, (tz, close, opening) in cases.items():
            with self.subTest(case=name):
                d = self.diary(tz=tz)
                tokens = d.session("s").work(f"{opening}T16:30:00", f"{opening}T17:00:00", f"{opening}T17:00:01",
                                             f"{opening}T17:30:00", f"{close}T17:00:00")
                run = d.run("weekly", now=f"{close}T17:05:00")
                self.assertEqual(run.tokens, once(tokens[2:]))
                self.assertTrue(run.digest.startswith(f"Work digest for {opening} 17:00 to {close} 17:00"), run.digest)

    def test_an_entry_without_a_timestamp_goes_with_the_one_before_it(self):
        d = self.diary("2026-12-11.md")
        s = d.session("s")
        before = s.work("2026-12-18T16:00:00", None)
        after = s.work("2026-12-18T18:00:00", None, None)
        self.assertEqual(d.run("weekly", now="2026-12-19T10:00:00").tokens, once(before))
        self.assertEqual(d.run("weekly", now="2026-12-25T17:05:00").tokens, once(after))

    def test_a_report_of_the_original_tool_is_a_mark(self):
        """The frozen CLI makes its Friday report; the plugin goes on from there and leaves its store alone."""
        w = self.world()
        original = Diary(w, reference_launch())
        s = original.session("s")
        first = s.work("2026-12-16T10:00:00")
        second = s.work("2026-12-18T18:00:00", "2026-12-22T10:00:00")
        run = original.run("weekly", now="2026-12-18T17:05:00")
        self.assertEqual((run.status, run.written(), run.tokens), (0, ["2026-12-18.md"], once(first)))
        self.assertTrue(original.store_state(), "the original tool left records and a state")

        d = self.diary(world=w)
        d.sessions, d.work = original.sessions, original.work
        self.assertEqual(d.run("weekly", now="2026-12-21T09:00:00").written(), [])
        self.assertEqual(d.run("weekly", now="2026-12-25T17:05:00").tokens, once(second))


class FailuresAndAbsences(DiaryCase):

    def test_a_failed_friday_is_retried_at_every_slot_and_joins_the_next_report(self):
        d = self.diary("2026-12-11.md")
        s = d.session("s")
        week = s.work("2026-12-14T10:00:00", "2026-12-18T17:00:00")
        later = s.work("2026-12-18T17:02:00", "2026-12-21T08:00:00", "2026-12-24T10:00:00")
        d.model(works=False)
        for now in ("2026-12-18T17:05:00", "2026-12-21T09:00:00", "2026-12-22T09:00:00"):
            with self.subTest(slot=now):
                run = d.run("weekly", now=now)
                self.assertEqual((run.status, run.stdout, run.stderr), (1, "", ""), "the job is silent")
                self.assertEqual(run.tokens, once(week), "the same span at every retry")
                self.assertEqual(run.after.keys(), {"2026-12-11.md", "2026-12-18.digest.md"})
                self.assertEqual(run.after["2026-12-18.digest.md"], run.digest)
                self.assertIn("report for 2026-12-18 failed: model exited with status 1: model is down; the digest is "
                              f"saved at {os.path.join(d.reports, '2026-12-18.digest.md')}\n", run.log)

        d.model(works=True)
        run = d.run("weekly", now="2026-12-25T17:05:00")
        self.assertEqual((run.status, run.written()), (0, ["2026-12-25.md"]))
        self.assertEqual(run.tokens, once(week + later), "the failed week is in the next report")
        self.assertTrue(run.digest.startswith("Work digest for 2026-12-11 17:00 to 2026-12-25 17:00"), run.digest)
        self.assertIsNone(STRETCH.search(run.log), "nothing was left out")
        self.assertEqual(d.run("weekly", now="2026-12-26T10:00:00").prompts, [])

    def test_a_retry_that_works_writes_the_report_of_the_failed_week_only(self):
        d = self.diary("2026-12-11.md")
        s = d.session("s")
        week, later = s.work("2026-12-14T10:00:00"), s.work("2026-12-19T09:00:00")
        d.model(works=False)
        self.assertEqual(d.run("weekly", now="2026-12-18T17:05:00").status, 1)
        d.model(works=True)
        retry = d.run("weekly", now="2026-12-19T10:00:00")
        self.assertEqual((retry.status, retry.written(), retry.tokens), (0, ["2026-12-18.md"], once(week)))
        self.assertEqual(d.run("weekly", now="2026-12-25T17:05:00").tokens, once(later))

    def test_a_computer_that_was_off_for_two_weeks_reports_them_together(self):
        d = self.diary("2026-12-04.md")
        tokens = d.session("s").work("2026-12-04T17:00:01", "2026-12-10T10:00:00", "2026-12-18T17:00:00")
        run = d.run("weekly", now="2026-12-20T12:00:00")
        self.assertEqual((run.status, run.written(), run.tokens), (0, ["2026-12-18.md"], once(tokens)))
        self.assertIsNone(STRETCH.search(run.log), "the 14 days reach back to the last report")

    def test_after_four_weeks_the_uncovered_stretch_is_named_and_its_range_covers_it(self):
        for program in ("osascript", "notify-send"):
            with self.subTest(notifier=program):
                self.check_absence(program)

    def check_absence(self, program):
        w = self.world()
        w.install_fake_notifier(program)
        d = self.diary("2026-11-20.md", world=w)
        s = d.session("s")
        tokens = s.work("2026-11-20T17:00:00", "2026-11-20T17:00:01", "2026-11-28T10:00:00", "2026-12-04T17:00:00",
                        "2026-12-04T17:00:01", "2026-12-17T10:00:00")
        reported, uncovered, covered = tokens[:1], tokens[1:4], tokens[4:]
        run = d.run("weekly", now="2026-12-19T12:00:00", env=w.notify_env())
        self.assertEqual((run.status, run.written(), run.tokens), (0, ["2026-12-18.md"], once(covered)))

        shown = "\n".join(read_file(os.path.join(w.capture, name)) for name in sorted(os.listdir(w.capture))
                          if name.startswith(program))
        self.assertIn("The report for 2026-12-18 is ready.", shown)
        named = {source: STRETCH.search(text) for source, text in (("log", run.log), ("notification", shown))}
        for source, match in named.items():
            self.assertIsNotNone(match, f"the {source} names no --from/--to:\n{run.log}\n{shown}")
        self.assertEqual(named["log"].groups(), named["notification"].groups())

        start, end = named["log"].groups()
        self.assertEqual((start, end), ("2026-11-20T17:00", "2026-12-04T17:00"))
        request = d.run("report", "--from", start, "--to", end, now="2026-12-19T13:00:00")
        self.assertEqual(request.status, 0, request.stderr)
        self.assertEqual(request.tokens, once(uncovered), "all of the stretch and nothing that was reported")
        self.assertNotIn(reported[0], request.digest)

        following = d.run("weekly", now="2026-12-26T10:00:00")
        self.assertIsNone(STRETCH.search(following.log), "it is named once, by the report that left it out")

    def test_a_first_report_names_no_uncovered_stretch(self):
        d = self.diary()
        d.session("s").work("2026-11-02T10:00:00", "2026-12-17T10:00:00")
        run = d.run("weekly", now="2026-12-18T17:05:00")
        self.assertEqual(run.written(), ["2026-12-18.md"])
        self.assertIsNone(STRETCH.search(run.log))

    def test_a_span_without_work_is_reported_without_a_model_run_and_is_a_mark(self):
        for name, mark in (("one week", "2026-12-11.md"), ("two weeks", "2026-12-04.md")):
            with self.subTest(span=name):
                d = self.diary(mark, world=self.world(skill=False))
                d.session("s").prompt("/weekly-report last", "2026-12-15T10:00:00")
                run = d.run("weekly", now="2026-12-18T17:05:00")
                self.assertEqual((run.status, run.stdout, run.prompts, run.written()),
                                 (0, d.printed_path("2026-12-18.md"), [], ["2026-12-18.md"]))
                self.assertIn("No work sessions", d.report("2026-12-18.md"))
                if name == "one week":
                    self.assertEqual(d.report("2026-12-18.md"), "Week of 2026-12-11 to 2026-12-18\n\n"
                                     "No work sessions were recorded in this period.\n")
                self.assertEqual(d.run("weekly", now="2026-12-19T10:00:00").written(), [])

    def test_two_runs_at_once_leave_one_whole_report(self):
        d = self.diary("2026-12-11.md")
        week, later = d.session("s").work("2026-12-14T10:00:00", "2026-12-19T10:00:00")
        d.write_transcripts("2026-12-21T09:00:00")
        step = Step("weekly", now="2026-12-21T09:00:00")
        both = d.w.run_step(plugin_launch(), Step(parallel=[step, step], name="two runs"))
        self.assertEqual(both.status, 0, both.stderr)
        path = d.printed_path("2026-12-18.md")
        self.assertIn(both.stdout, (path, path * 2), "a run that finds the report of the other prints nothing")
        self.assertEqual(sorted(os.listdir(d.reports)), ["2026-12-11.md", "2026-12-18.md"], "no temporary file is left")
        self.assertEqual(d.report("2026-12-18.md"), "- Shipped the planned reporting work.\n")
        self.assertIn(week, d.everything_written())
        self.assertEqual(d.run("weekly", now="2026-12-25T17:05:00").tokens, once([later]))

    def test_an_unreadable_transcript_is_logged_and_the_others_are_reported(self):
        if os.geteuid() == 0:
            self.skipTest("a root user can read a file without permissions")
        d = self.diary("2026-12-11.md")
        locked = d.session("locked").work("2026-12-14T10:00:00")
        readable = d.session("readable").work("2026-12-15T10:00:00")
        d.write_transcripts("2026-12-18T17:05:00")
        path = os.path.join(d.w.projects, "-work-alpha", "locked.jsonl")
        os.chmod(path, 0)
        result = d.w.run_step(plugin_launch(), Step("weekly", now="2026-12-18T17:05:00"))
        os.chmod(path, 0o600)
        self.assertEqual(result.status, 0, result.stderr)
        self.assertIn(path, d.log_text())
        prompt = read_file(os.path.join(d.w.capture, "call-1.stdin"))
        self.assertEqual(tokens_in(prompt), once(readable))

        # The remedy for a report that missed work is a range report.
        request = d.run("report", "--from", "2026-12-11T17:00", "--to", "2026-12-18T17:00", now="2026-12-19T10:00:00")
        self.assertEqual(request.tokens, once(locked + readable))


if __name__ == "__main__":
    unittest.main()
