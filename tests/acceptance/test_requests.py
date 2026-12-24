"""Reports on request: previews without a range, and ranges with `--from` and `--to`. Neither ever moves the mark."""

import json
import os
import re
import unittest

from wl_acc_diary import DiaryCase, once, tokens_in
from wl_acc_support import DIGEST_JSON_KEYS, read_file, snapshot

MONDAY = "2026-12-21T09:00:00"
DRAFT = "2026-12-25.draft.md"
MODEL_REPORT = "- Shipped the planned reporting work.\n"
EDITED = "- Edited by hand.\n"
ONE_LINE = r"\Aworklog: [^\n]+\n\Z"
MAY_BE_INCOMPLETE = re.compile(r"Transcripts before (.+?) may have been deleted, so this report may be incomplete "
                               r"before then")


class RequestCase(DiaryCase):

    def assert_refused(self, run, status, *mentions):
        """One line on stderr, nothing on stdout, no model run and no file."""
        self.assertEqual((run.status, run.stdout), (status, ""), run.stderr)
        self.assertRegex(run.stderr, ONE_LINE)
        for mention in mentions:
            self.assertIn(mention, run.stderr)
        self.assertEqual((run.prompts, run.written()), ([], []))

    def span(self, d, *args, now=MONDAY):
        """(start, end) that `digest --json` gives, and the whole payload."""
        run = d.run("digest", "--json", *args, now=now)
        self.assertEqual(run.status, 0, run.stderr)
        payload = json.loads(run.stdout)
        self.assertLessEqual(DIGEST_JSON_KEYS, set(payload))  # test_report_skill.py names the other two
        self.assertEqual(set(payload["span"]), {"start", "end"})
        return (payload["span"]["start"], payload["span"]["end"]), payload

    def diary_with_old_transcript(self, *reports):
        """An old transcript, so that no range that starts after October needs the warning about deleted ones."""
        d = self.diary(*reports)
        d.session("ancient").prompt("Work of long ago", "2026-10-01T10:00:00")
        return d


class Previews(RequestCase):

    def test_a_preview_starts_where_the_next_scheduled_report_will(self):
        cases = {  # reports that exist, now -> the start
            "last Friday's report exists": (["2026-12-18.md"], MONDAY, "2026-12-18T17:00:00-06:00"),
            "last Friday's report is missing": (["2026-12-11.md"], MONDAY, "2026-12-11T17:00:00-06:00"),
            "two reports are missing": (["2026-12-04.md"], MONDAY, "2026-12-04T17:00:00-06:00"),
            "more are missing": (["2026-11-20.md"], MONDAY, "2026-12-04T17:00:00-06:00"),
            "there is no report": ([], MONDAY, "2026-12-04T17:00:00-06:00"),
            "only a draft and a range": (["2026-12-18.draft.md", "2026-12-11--2026-12-18.md"], MONDAY,
                                         "2026-12-04T17:00:00-06:00"),
            "still missing on Thursday": (["2026-12-11.md"], "2026-12-24T09:00:00", "2026-12-11T17:00:00-06:00"),
            "before the close of the week": (["2026-12-11.md"], "2026-12-18T16:59:59", "2026-12-11T17:00:00-06:00"),
            "after a clock change": (["2026-10-23.md"], "2026-11-02T09:00:00", "2026-10-23T17:00:00-05:00"),
        }
        for name, (reports, now, start) in cases.items():
            with self.subTest(case=name):
                d = self.diary(*reports)
                span, _payload = self.span(d, now=now)
                self.assertEqual(span, (start, now + "-06:00"))

    def test_the_newest_work_is_shown_even_while_last_fridays_report_is_missing(self):
        d = self.diary("2026-12-11.md")
        tokens = d.session("s").work("2026-12-11T17:00:00", "2026-12-15T10:00:00", "2026-12-19T10:00:00",
                                     "2026-12-21T08:59:59")
        shown = d.run("digest", now=MONDAY)
        self.assertEqual((shown.status, shown.stderr), (0, ""))
        self.assertEqual(tokens_in(shown.stdout), once(tokens[1:]))
        self.assertTrue(shown.stdout.startswith("Work digest for 2026-12-11 17:00 to 2026-12-21 09:00"), shown.stdout)

        preview = d.run("report", now=MONDAY)
        self.assertEqual((preview.status, preview.stdout, preview.written()), (0, d.printed_path(DRAFT), [DRAFT]))
        self.assertEqual(preview.digest, shown.stdout, "the model gets the digest that the command prints")

        self.assertEqual(d.run("weekly", now=MONDAY).tokens, once(tokens[1:2]), "it ends at the close")
        self.assertEqual(tokens_in(d.run("digest", now=MONDAY).stdout), once(tokens[2:]))

    def test_a_preview_of_exactly_one_week_has_the_usual_first_line(self):
        d = self.diary("2026-12-18.md")
        tokens = d.session("s").work("2026-12-18T17:00:01", "2026-12-25T17:00:00")
        shown = d.run("digest", now="2026-12-25T17:00:00").stdout
        self.assertEqual(shown.splitlines()[0], "Work digest for the week closing Friday 2026-12-25 "
                                                "(2026-12-18 17:00 to 2026-12-25 17:00)")
        self.assertEqual(tokens_in(shown), once(tokens))

    def test_the_draft_is_named_for_the_friday_that_closes_the_current_week(self):
        for now, friday in ((MONDAY, "2026-12-25"), ("2026-12-25T16:59:59", "2026-12-25"),
                            ("2026-12-25T17:00:01", "2027-01-01")):
            with self.subTest(now=now):
                d = self.diary("2026-12-18.md")
                path = os.path.join(d.reports, friday + ".draft.md")
                _span, payload = self.span(d, now=now)
                self.assertEqual((payload["report_path"], payload["report_exists"]), (path, False))
                saved = d.run("save", now=now, stdin="\n  - Mine\n- Second\n\n")
                self.assertEqual((saved.status, saved.stdout, saved.stderr), (0, path + "\n", ""))
                self.assertEqual(d.report(friday + ".draft.md"), "- Mine\n- Second\n")
                self.assertTrue(self.span(d, now=now)[1]["report_exists"])

    def test_a_draft_is_replaced_by_every_request_even_when_it_was_edited(self):
        d = self.diary("2026-12-18.md")
        d.session("s").work("2026-12-20T10:00:00")
        requests = ((("report",), None, MODEL_REPORT), (("save",), "- Saved\n", "- Saved\n"),
                    (("report", "--force"), None, MODEL_REPORT), (("save", "--force"), "* Again\n", "* Again\n"))
        for args, stdin, expected in requests:
            with self.subTest(args=args):
                d.add_report(DRAFT, EDITED)
                run = d.run(*args, stdin=stdin, now=MONDAY)
                self.assertEqual((run.status, run.stdout, run.stderr, run.written()),
                                 (0, d.printed_path(DRAFT), "", [DRAFT]))
                self.assertEqual(d.report(DRAFT), expected)

    def test_a_failed_preview_keeps_its_digest_beside_the_draft(self):
        d = self.diary("2026-12-18.md")
        tokens = d.session("s").work("2026-12-20T10:00:00")
        d.add_report(DRAFT, EDITED)
        d.model(works=False)
        run = d.run("report", now=MONDAY)
        self.assertEqual((run.status, run.stdout, run.written()), (1, "", ["2026-12-25.draft.digest.md"]))
        self.assertEqual(tokens_in(d.report("2026-12-25.draft.digest.md")), once(tokens))
        self.assertEqual(d.report(DRAFT), EDITED)
        self.assertIn("report for 2026-12-25.draft failed: model exited with status 1: model is down; the digest is "
                      f"saved at {os.path.join(d.reports, '2026-12-25.draft.digest.md')}\n", run.log)

    def test_a_report_on_request_says_how_it_ended(self):
        """A notification either way, naming the draft's Friday or the range; a failure also on stderr."""
        d = self.diary_with_old_transcript("2026-12-18.md")
        d.session("s").work("2026-12-15T10:00:00", "2026-12-20T10:00:00")
        d.w.install_fake_notifier("notify-send")
        between = ("--from", "2026-12-14T17:00", "--to", "2026-12-15T17:00")
        requests = ((("report",), "2026-12-25.draft", ("2026-12-25",)),
                    (("report", *between), "2026-12-14T1700--2026-12-15T1700", ("2026-12-14", "2026-12-15")))
        for args, name, dates in requests:
            for works, outcome in ((False, "failed"), (True, "ready")):
                with self.subTest(args=args, outcome=outcome):
                    d.model(works=works)
                    before = self.notifications(d)
                    run = d.run(*args, now=MONDAY, env=d.w.notify_env())
                    self.assertEqual(run.status, 0 if works else 1, run.stderr)
                    if works:
                        self.assertEqual((run.stdout, run.stderr, run.written()),
                                         (d.printed_path(name + ".md"), "", [name + ".md"]))
                    else:
                        self.assertEqual((run.stdout, run.written()), ("", [name + ".digest.md"]))
                        self.assertRegex(run.stderr, ONE_LINE)
                        self.assertIn("model is down", run.stderr)
                        self.assertIn(os.path.join(d.reports, name + ".digest.md"), run.stderr)
                    messages = self.notifications(d)[len(before):]
                    self.assertEqual(len(messages), 1, "one notification")
                    for word in (outcome, *dates):
                        self.assertIn(word, messages[0])

    def notifications(self, d):
        """The text of every notify-send call so far."""
        names = [name for name in os.listdir(d.w.capture) if re.match(r"notify-send-\d+\.argv$", name)]
        return [read_file(os.path.join(d.w.capture, f"notify-send-{number}.argv"))
                for number in range(1, len(names) + 1)]

    def test_a_preview_without_work_needs_no_model(self):
        d = self.diary("2026-12-18.md", world=self.world(skill=False))
        self.assertIn("No work sessions were recorded in this window.", d.run("digest", now=MONDAY).stdout)
        run = d.run("report", now=MONDAY)
        self.assertEqual((run.status, run.stdout, run.prompts, run.written()), (0, d.printed_path(DRAFT), [], [DRAFT]))
        self.assertIn("No work sessions", d.report(DRAFT))

    def test_text_that_is_no_report_is_not_saved(self):
        d = self.diary("2026-12-18.md")
        d.session("s").work("2026-12-01T10:00:00")
        d.add_report(DRAFT, EDITED)
        for args in ((), ("--from", "2026-12-14")):
            for text in ("", "  \n\n", "Only prose.\n", "-not a bullet\n*neither\n"):
                with self.subTest(args=args, text=text):
                    self.assert_refused(d.run("save", *args, stdin=text, now=MONDAY), 1)
        self.assertEqual(d.report(DRAFT), EDITED)

    def test_bytes_that_are_not_utf_8_are_replaced(self):
        d = self.diary("2026-12-18.md")
        self.assertEqual(d.run("save", stdin=b"- caf\xe9 and \xff\n", now=MONDAY).status, 0)
        self.assertEqual(d.report(DRAFT), "- caf\ufffd and \ufffd\n")


class Ranges(RequestCase):

    def test_dates_include_the_last_day_and_times_are_exact(self):
        times = ("2026-12-01T00:00:00", "2026-12-01T00:00:01", "2026-12-10T09:30:00", "2026-12-10T09:30:01",
                 "2026-12-15T23:59:59", "2026-12-16T00:00:00", "2026-12-16T00:00:01", "2026-12-21T08:00:00")
        cases = (  # arguments, the first and the last entry in the range, the span
            (("--from", "2026-12-01", "--to", "2026-12-15"), 1, 5, ("2026-12-01T00:00:00", "2026-12-16T00:00:00")),
            (("--from", "2026-12-10", "--to", "2026-12-10"), 2, 3, ("2026-12-10T00:00:00", "2026-12-11T00:00:00")),
            (("--from", "2026-12-10T09:30"), 3, 7, ("2026-12-10T09:30:00", MONDAY)),
            (("--from", "2026-12-01", "--to", "2026-12-10T09:30"), 1, 2, ("2026-12-01T00:00:00",
                                                                          "2026-12-10T09:30:00")),
            (("--to", "2026-12-15", "--from", "2026-12-10T09:31"), 4, 5, ("2026-12-10T09:31:00",
                                                                          "2026-12-16T00:00:00")),
        )
        d = self.diary_with_old_transcript("2026-12-11.md", "2026-12-18.md")  # all of it but the last was reported
        tokens = d.session("s").work(*times)
        for args, first, last, (start, end) in cases:
            with self.subTest(args=args):
                span, payload = self.span(d, *args)
                self.assertEqual(span, (start + "-06:00", end + "-06:00"))
                self.assertEqual([token for session in payload["sessions"] for token in session["commits"]],
                                 tokens[first:last + 1])
                shown = d.run("digest", *args, now=MONDAY)
                self.assertEqual((shown.status, shown.stderr, shown.written()), (0, "", []))
                self.assertEqual(shown.stdout.splitlines()[0][:52], f"Work digest for {start[:10]} {start[11:16]} to "
                                                                    f"{end[:10]} {end[11:16]}")
                run = d.run("report", *args, "--force", now=MONDAY)
                self.assertEqual((run.status, run.stdout, run.stderr), (0, payload["report_path"] + "\n", ""))
                self.assertEqual(run.digest, shown.stdout)

    def test_a_range_file_is_named_as_the_range_was_given(self):
        cases = (
            (("--from", "2026-12-01", "--to", "2026-12-15"), "2026-12-01--2026-12-15.md", False),
            (("--from", "2026-12-01T17:00", "--to", "2026-12-15T09:05"), "2026-12-01T1700--2026-12-15T0905.md", False),
            (("--from", "2026-12-01T00:00", "--to", "2026-12-15"), "2026-12-01T0000--2026-12-15.md", False),
            (("--from", "2026-12-11T17:00", "--to", "2026-12-18T17:00"), "2026-12-11T1700--2026-12-18T1700.md", False),
            (("--from", "2026-12-01"), "2026-12-01--2026-12-21.md", False),
            (("--from", "2026-12-01", "--to", "2027-02-01"), "2026-12-01--2026-12-21.md", True),
            (("--from", "2026-12-01", "--to", "2026-12-22"), "2026-12-01--2026-12-21.md", True),
            (("--from", "2026-12-01", "--to", "2026-12-21"), "2026-12-01--2026-12-21.md", False),  # today: no note
        )
        for args, name, has_note in cases:
            with self.subTest(args=args):
                d = self.diary_with_old_transcript("2026-12-18.md")
                d.session("s").work("2026-12-14T10:00:00")
                path = os.path.join(d.reports, name)
                span, payload = self.span(d, *args)
                self.assertEqual((payload["report_path"], payload["report_exists"]), (path, False))
                run = d.run("report", *args, now=MONDAY)
                self.assertEqual((run.status, run.stdout, run.written()), (0, path + "\n", [name]))
                self.assertEqual(d.report(name), MODEL_REPORT)
                if name.endswith("2026-12-21.md"):
                    self.assertEqual(span[1], MONDAY + "-06:00")
                if has_note:
                    self.assertRegex(run.stderr, ONE_LINE)
                else:
                    self.assertEqual(run.stderr, "")
                saved = d.run("save", *args, "--force", stdin="- Mine\n", now=MONDAY)
                self.assertEqual((saved.status, saved.stdout), (0, path + "\n"))
                self.assertEqual(d.report(name), "- Mine\n")
                self.assertTrue(self.span(d, *args)[1]["report_exists"])

    def test_a_range_moves_no_mark_even_when_it_is_the_last_week(self):
        d = self.diary_with_old_transcript("2026-12-11.md")
        week, later = d.session("s").work("2026-12-15T10:00:00", "2026-12-19T10:00:00")
        whole_week = ("--from", "2026-12-11T17:00", "--to", "2026-12-18T17:00")
        self.assertEqual(d.run("report", *whole_week, now=MONDAY).tokens, once([week]))
        self.assertEqual(d.run("save", *whole_week, "--force", stdin="- Mine\n", now=MONDAY).status, 0)
        scheduled = d.run("weekly", now=MONDAY)
        self.assertEqual((scheduled.written(), scheduled.tokens), (["2026-12-18.md"], once([week])))
        self.assertEqual(tokens_in(d.run("digest", now=MONDAY).stdout), once([later]))

    def test_an_existing_range_file_is_replaced_only_with_force(self):
        args, name = ("--from", "2026-12-01", "--to", "2026-12-15"), "2026-12-01--2026-12-15.md"
        d = self.diary_with_old_transcript("2026-12-18.md")
        tokens = d.session("s").work("2026-12-14T10:00:00")
        d.add_report(name, EDITED)
        for command, stdin in (("report", None), ("save", "- Mine\n")):
            with self.subTest(command=command):
                run = d.run(command, *args, stdin=stdin, now=MONDAY)
                self.assert_refused(run, 1, name, "--force")
                self.assertEqual(d.report(name), EDITED)
        shown = d.run("digest", *args, now=MONDAY)
        self.assertEqual((shown.status, tokens_in(shown.stdout)), (0, once(tokens)), "a digest writes no file")

        d.model(works=False)
        failed = d.run("report", *args, "--force", now=MONDAY)
        self.assertEqual((failed.status, failed.stdout), (1, ""))
        self.assertEqual(failed.written(), ["2026-12-01--2026-12-15.digest.md"])
        self.assertEqual(tokens_in(d.report("2026-12-01--2026-12-15.digest.md")), once(tokens))
        self.assertEqual(d.report(name), EDITED, "a failed run replaces nothing")

        d.model(works=True)
        replaced = d.run("report", *args, "--force", now=MONDAY)
        self.assertEqual((replaced.stdout, replaced.written()), (d.printed_path(name), [name]))
        self.assertEqual(d.report(name), MODEL_REPORT)
        forced = d.run("save", *args, "--force", stdin="- Mine\n", now=MONDAY)
        self.assertEqual((forced.status, d.report(name)), (0, "- Mine\n"))

    def test_impossible_ranges_are_refused_in_one_line(self):
        cases = {
            "reversed": ("--from", "2026-12-15", "--to", "2026-12-14"),
            "empty": ("--from", "2026-12-15T10:00", "--to", "2026-12-15T10:00"),
            "ends at midnight of its first day": ("--from", "2026-12-15", "--to", "2026-12-15T00:00"),
            "starts now": ("--from", "2026-12-21T09:00"),
            "starts later today": ("--from", "2026-12-21T09:01"),
            "starts tomorrow": ("--from", "2026-12-22"),
            "all in the future": ("--from", "2026-12-24", "--to", "2026-12-31"),
        }
        d = self.diary("2026-12-18.md")
        d.session("s").work("2026-12-15T10:00:00", "2026-12-20T10:00:00")
        for name, args in cases.items():
            for command in ("digest", "report", "save"):
                with self.subTest(case=name, command=command):
                    self.assert_refused(d.run(command, *args, stdin="- Mine\n", now=MONDAY), 2)

    def test_malformed_dates_and_an_end_alone_are_usage_errors(self):
        malformed = ("2026-12-1", "20261201", "2026-13-01", "2026-02-30", "2026-12-01T17", "2026-12-01T17:00:00",
                     "2026-12-01 17:00", "2026-12-01T25:00", "2026-12-01T17:60", "2026-12-01T17:00Z", "2026-12-01\n",
                     "\u0662\u0660\u0662\u0666-12-01", "yesterday", "")
        cases = [("digest", "--from", text) for text in malformed]
        cases += [("digest", "--from", "2026-12-01", "--to", text) for text in ("2026-12-32", "tomorrow", "")]
        cases += [(command, "--to", "2026-12-15") for command in ("digest", "report", "save")]
        cases += [("report", "--from", "soon"), ("save", "--from", "soon")]
        d = self.diary("2026-12-18.md")
        d.session("s").work("2026-12-15T10:00:00")
        before = snapshot(d.w.worklog)
        for args in cases:
            with self.subTest(args=args):
                run = d.run(*args, stdin="- Mine\n", now=MONDAY)
                self.assertEqual((run.status, run.stdout, run.prompts), (2, "", []), run.stderr)
                self.assertIn("usage: worklog", run.stderr)
                self.assertNotIn("unrecognized arguments", run.stderr)
        self.assert_same_tree(before, snapshot(d.w.worklog))


class Reach(RequestCase):
    """What a range says when its start is older than the oldest transcript on disk."""

    ARGS, NAME = ("--from", "2026-12-01", "--to", "2026-12-15"), "2026-12-01--2026-12-15.md"

    def assert_warned(self, line, date):
        match = MAY_BE_INCOMPLETE.search(line)
        self.assertIsNotNone(match, line)
        self.assertIn(date, match.group(1), "the last change of the oldest transcript")

    def test_a_range_older_than_the_oldest_transcript_says_so_everywhere(self):
        d = self.diary("2026-12-18.md")
        tokens = d.session("s").work("2026-12-10T10:00:00")
        d.session("t").work("2026-12-20T10:00:00")
        shown = d.run("digest", *self.ARGS, now=MONDAY)
        self.assertEqual((shown.status, tokens_in(shown.stdout)), (0, once(tokens)))
        self.assertRegex(shown.stderr, ONE_LINE)
        self.assert_warned(shown.stderr, "2026-12-10")
        heading = shown.stdout.split("\n## ")[0].splitlines()
        self.assertTrue(heading[0].startswith("Work digest for 2026-12-01 00:00 to 2026-12-16 00:00"), heading)
        self.assertNotIn("Transcripts before", heading[0], "a line of its own")
        self.assert_warned("\n".join(heading[1:]), "2026-12-10")

        run = d.run("report", *self.ARGS, now=MONDAY)
        self.assertEqual((run.status, run.stdout), (0, d.printed_path(self.NAME)))
        self.assertRegex(run.stderr, ONE_LINE)
        lines = d.report(self.NAME).splitlines()
        self.assert_warned(lines[0], "2026-12-10")
        self.assertEqual(lines[-1] + "\n", MODEL_REPORT)

        d.model(works=False)
        self.assertEqual(d.run("report", *self.ARGS, "--force", now=MONDAY).status, 1)
        self.assert_warned(d.report("2026-12-01--2026-12-15.digest.md"), "2026-12-10")

    def test_a_saved_report_carries_the_sentence_too(self):
        d = self.diary("2026-12-18.md")
        d.session("s").work("2026-12-10T10:00:00")
        saved = d.run("save", *self.ARGS, stdin="- Mine\n", now=MONDAY)
        self.assertEqual((saved.status, saved.stdout), (0, os.path.join(d.reports, self.NAME) + "\n"))
        self.assert_warned(saved.stderr, "2026-12-10")
        lines = d.report(self.NAME).splitlines()
        self.assert_warned(lines[0], "2026-12-10")
        self.assertEqual(lines[-1], "- Mine")

        again = d.run("save", *self.ARGS, "--force", stdin=d.report(self.NAME), now=MONDAY)
        self.assertEqual(again.status, 0)
        self.assertEqual(len(MAY_BE_INCOMPLETE.findall(d.report(self.NAME))), 1, "it is not added a second time")

    def test_a_range_without_work_says_it_without_a_model_run(self):
        d = self.diary("2026-12-18.md", world=self.world(skill=False))
        d.session("s").work("2026-12-20T10:00:00")
        run = d.run("report", *self.ARGS, now=MONDAY)
        self.assertEqual((run.status, run.prompts, run.written()), (0, [], [self.NAME]))
        self.assert_warned(d.report(self.NAME).splitlines()[0], "2026-12-20")
        self.assertIn("No work sessions", d.report(self.NAME))

    def test_the_oldest_transcript_of_all_projects_counts_and_only_its_last_change(self):
        cases = {  # (project, times of an extra session) -> the oldest change, whether the range is safe
            "an older one": ("-work-beta", ["2026-11-20T10:00:00"], "2026-11-20T10:00:00-06:00", True),
            "an older scratch one": ("-private-tmp-x", ["2026-11-20T10:00:00"], "2026-11-20T10:00:00-06:00", True),
            "a long-lived one": ("-work-beta", ["2026-11-20T10:00:00", "2026-12-20T10:00:00"],
                                 "2026-12-10T10:00:00-06:00", False),
            "changed just after the start": ("-work-beta", ["2026-12-01T00:00:01"], "2026-12-01T00:00:01-06:00", False),
            "changed at the start": ("-work-beta", ["2026-12-01T00:00:00"], "2026-12-01T00:00:00-06:00", True),
        }
        for name, (project, times, oldest, safe) in cases.items():
            with self.subTest(case=name):
                d = self.diary("2026-12-18.md")
                d.session("s").work("2026-12-10T10:00:00")
                d.session("extra", project=project).work(*times)
                run = d.run("digest", *self.ARGS, now=MONDAY)
                self.assertEqual(run.status, 0)
                self.assertEqual((run.stderr == "", MAY_BE_INCOMPLETE.search(run.stdout) is None), (safe, safe))
                self.assertEqual(self.span(d, *self.ARGS)[1]["oldest_available"], oldest)

    def test_without_any_transcript_it_says_that_none_were_found(self):
        d = self.diary("2026-12-18.md")
        run = d.run("report", *self.ARGS, now=MONDAY)
        self.assertEqual((run.status, run.prompts, run.written()), (0, [], [self.NAME]))
        self.assertRegex(run.stderr, ONE_LINE)
        for text in (run.stderr, d.report(self.NAME).splitlines()[0]):
            self.assertRegex(text, r"(?i)\bno\b.*transcripts|transcripts.*\bnone\b")
        self.assertIsNone(self.span(d, *self.ARGS)[1]["oldest_available"])

    def test_scheduled_reports_and_previews_do_not_warn(self):
        d = self.diary()
        d.session("s").work("2026-12-17T10:00:00")
        for args, name in ((("weekly",), "2026-12-18.md"), (("report",), DRAFT)):
            with self.subTest(args=args):
                run = d.run(*args, now=MONDAY)
                self.assertEqual((run.status, run.stderr, run.written()), (0, "", [name]))
                self.assertNotIn("may have been deleted", "".join(run.prompts))
                self.assertNotIn("may have been deleted", d.report(name))


if __name__ == "__main__":
    unittest.main()
