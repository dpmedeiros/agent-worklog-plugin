"""What is on disk: private files, only the plugin's own, and the store of the original tool left as it was."""

import json
import os
import unittest

from wl_acc_diary import Diary, DiaryCase, once, tokens_in
from wl_acc_support import make_record, reference_launch, snapshot, write_file

NOW = "2026-12-21T09:00:00"
RANGE = ("--from", "2026-12-10", "--to", "2026-12-16")
LOG_LINE = r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d \S"


def run_everything(d, now):
    """Every command that reads the work, with a failing and with a working model."""
    runs = [d.run("digest", now=now), d.run("digest", "--json", *RANGE, now=now)]
    d.model(works=False)
    runs += [d.run("weekly", now=now), d.run("report", now=now), d.run("report", *RANGE, now=now)]
    d.model(works=True)
    runs += [d.run("weekly", now=now), d.run("report", now=now), d.run("report", *RANGE, now=now),
             d.run("save", now=now, stdin="- Mine\n"), d.run("save", *RANGE, "--force", now=now, stdin="- Mine\n")]
    return runs


class Files(DiaryCase):

    def test_the_data_directory_holds_only_reports_and_logs_and_only_the_owner_can_read_them(self):
        d = self.diary()
        d.session("old").prompt("Old work", "2026-11-01T10:00:00")
        d.session("s").work("2026-12-15T10:00:00", "2026-12-20T10:00:00")
        skipped = d.session("skipped")
        skipped.work("2026-12-15T10:00:00", "2026-12-20T10:00:00")
        skipped.skip("2026-12-20T11:00:00")
        d.write_transcripts(NOW)
        previous = os.umask(0)
        self.addCleanup(os.umask, previous)
        runs = run_everything(d, NOW)
        os.umask(previous)
        self.assertEqual([run.status for run in runs], [0, 0, 1, 1, 1, 0, 0, 0, 0, 0])

        tree = snapshot(d.w.worklog)
        self.assertEqual(sorted(tree), ["logs", "logs/worklog.log", "reports"] + ["reports/" + name for name in (
            "2026-12-10--2026-12-16.digest.md", "2026-12-10--2026-12-16.md", "2026-12-18.digest.md", "2026-12-18.md",
            "2026-12-25.draft.digest.md", "2026-12-25.draft.md")])
        for path, entry in tree.items():
            with self.subTest(path=path):
                self.assertEqual(entry.mode, 0o700 if entry.kind == "dir" else 0o600)
                self.assertTrue(entry.kind == "dir" or entry.content.endswith("\n"))
        self.assertEqual(os.stat(d.w.worklog).st_mode & 0o777, 0o700)
        for line in d.log_text().splitlines():
            self.assertRegex(line, LOG_LINE)

    def test_a_digest_writes_nothing_at_all(self):
        d = self.diary()
        d.session("s").work("2026-12-15T10:00:00")
        for args in ((), ("--json",), RANGE):
            with self.subTest(args=args):
                self.assertEqual(d.run("digest", *args, now=NOW).status, 0)
        self.assertFalse(os.path.exists(d.w.worklog))


class OldStore(DiaryCase):

    def times(self, root):
        return {path: os.lstat(os.path.join(root, path)).st_mtime_ns for path in snapshot(root)}

    def test_the_records_of_the_original_tool_are_neither_read_nor_changed(self):
        """The records name work that no transcript has any more, and a state that made the original tool skip it."""
        w = self.world()
        original = Diary(w, reference_launch())
        gone, kept = original.session("gone"), original.session("kept")
        lost = gone.work("2026-12-14T10:00:00", "2026-12-15T10:00:00")
        tokens = kept.work("2026-12-14T12:00:00", "2026-12-19T10:00:00")
        self.assertEqual(original.run("weekly", now="2026-12-17T10:00:00").status, 0)
        os.remove(os.path.join(w.projects, "-work-alpha", "gone.jsonl"))
        w.add_record(make_record(w.tz, "planted", "2026-12-15T09:00:00", "2026-12-15T10:00:00", schema=1,
                                 commits=("T9999",)))
        write_file(os.path.join(w.worklog, "sessions", "2026", "12", "2026-12-15-broken.json"), "{not json")
        w.add_state("2026-12-17T10:00:00-06:00", "2026-12-20T23:00:00-06:00")
        sessions = os.path.join(w.worklog, "sessions")
        before, times = snapshot(sessions), self.times(sessions)
        self.assertGreater(len(before), 5)
        os.remove(os.path.join(w.worklog, "reports", "2026-12-11.md"))  # the first span then reaches back 14 days

        d = self.diary(world=w)
        original.deleted.add("gone")
        d.sessions, d.work, d.deleted = original.sessions, original.work, original.deleted
        runs = run_everything(d, NOW)
        for run in runs:
            for text in [run.stdout, *run.prompts]:
                for token in (*lost, "T9999"):
                    self.assertNotIn(token, text)
        self.assertEqual(tokens_in(runs[0].stdout), once(tokens))
        self.assertEqual(json.loads(runs[1].stdout)["sessions"][0]["commits"], tokens[:1])
        self.assertNotIn("broken", d.log_text())
        self.assert_same_tree(before, snapshot(sessions))
        self.assertEqual(times, self.times(sessions))


if __name__ == "__main__":
    unittest.main()
