"""The main story: one session, S, left open for days, from its first entry to a February request.

The runs are real processes with a frozen clock. Before each run the transcripts are written as they were at that time.
"""

import os
import unittest

from wl_acc_diary import DiaryCase, once, tokens_in

MARK, WEEK, NEXT = "2026-12-18.md", "2026-12-25.md", "2027-01-01.md"
DRAFT = "2027-01-01.draft.md"


class Story(DiaryCase):

    def test_a_session_that_stays_open_is_reported_piece_by_piece(self):
        d = self.diary()
        early = d.session("early", repo="beta").work("2026-12-01T10:00:00", "2026-12-08T10:00:00",
                                                     "2026-12-15T10:00:00")
        first = d.run("weekly", now="2026-12-18T17:05:00")
        self.assertEqual((first.status, first.written()), (0, [MARK]))
        self.assertEqual(first.tokens, once(early[1:]), "a first report covers 14 days")

        s = d.session("S")
        s.prompt("Start the exporter", "2026-12-21T09:00:00")
        before_close = s.work("2026-12-21T10:00:00", "2026-12-24T15:00:00", "2026-12-25T16:30:00",
                              "2026-12-25T17:00:00")
        after_close = s.work("2026-12-25T17:01:00", "2026-12-25T17:20:00")

        friday = d.run("weekly", now="2026-12-25T17:05:00")
        self.assertEqual((friday.status, friday.stdout, friday.written()), (0, d.printed_path(WEEK), [WEEK]))
        self.assertEqual(friday.tokens, once(before_close))
        self.assertEqual(friday.digest.splitlines()[0], "Work digest for the week closing Friday 2026-12-25 "
                                                        "(2026-12-18 17:00 to 2026-12-25 17:00)")

        for retry in ("2026-12-28T09:00:00", "2026-12-29T09:00:00"):
            with self.subTest(retry=retry):
                run = d.run("weekly", now=retry)
                self.assertEqual((run.status, run.stdout, run.prompts, run.written()), (0, "", [], []))

        shown = d.run("digest", now="2026-12-29T14:00:00")
        self.assertEqual((shown.status, shown.written()), (0, []))
        self.assertEqual(tokens_in(shown.stdout), once(after_close))
        self.assertTrue(shown.stdout.startswith("Work digest for 2026-12-25 17:00 to 2026-12-29 14:00"), shown.stdout)
        preview = d.run("report", now="2026-12-29T14:00:00")
        self.assertEqual((preview.status, preview.stdout, preview.written()), (0, d.printed_path(DRAFT), [DRAFT]))
        self.assertEqual(preview.tokens, once(after_close))

        in_the_week = s.work("2026-12-30T11:00:00", "2027-01-01T16:59:59")
        too_late = s.work("2027-01-04T08:00:00")
        login = d.run("weekly", now="2027-01-04T08:30:00")  # off on Friday: this is the run at login
        self.assertEqual((login.status, login.written()), (0, [NEXT]))
        self.assertEqual(login.tokens, once(after_close + in_the_week), "the preview did not move the mark")

        last = d.run("weekly", now="2027-01-08T17:05:00")
        self.assertEqual(last.tokens, once(too_late))

        # In February only S is left of December's transcripts: the last change of `early` is older than 30 days.
        fresh = d.session("fresh", repo="beta").work("2027-02-09T10:00:00")
        s.prompt("One more question", "2027-02-09T11:00:00")
        d.delete_older_than(30, "2027-02-10T10:00:00")
        self.assertEqual(d.deleted, {"early"})
        request = d.run("report", "--from", "2026-12-01", "--to", "2026-12-31", now="2027-02-10T10:00:00")
        name = "2026-12-01--2026-12-31.md"
        self.assertEqual((request.status, request.stdout, request.written()), (0, d.printed_path(name), [name]))
        self.assertEqual(request.tokens, once(before_close + after_close + in_the_week[:1]))
        self.assertNotIn(fresh[0], request.digest)
        warning = d.report(name).splitlines()[0]
        self.assertRegex(warning, r"^Transcripts before 2027-02-09.* may have been deleted, so this report may be "
                                  r"incomplete before then")
        self.assertIn(warning.rstrip("."), request.stderr)

        self.assertEqual([file for file in sorted(os.listdir(d.reports)) if file.count("-") == 2],
                         [MARK, WEEK, DRAFT, NEXT, "2027-01-08.md"])
        self.assertFalse(d.store_state(), "no session record and no state.json")


if __name__ == "__main__":
    unittest.main()
