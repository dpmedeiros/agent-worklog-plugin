"""`digest --dates`: the dates the report skill needs to choose a span, without a look at any session.

It prints one JSON object with the current time, the span of the preview and the week that closed last. The span and the
week must be those of `digest --json` at the same moment, whose own values are tested in `test_report_dates.py` and
`test_report_span.py`.
"""

import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract_kit as kit  # noqa: E402
import scheduling_kit as sched  # noqa: E402
import session_kit as sessions  # noqa: E402
import test_link_refresh as refresh  # noqa: E402
from session_kit import answered, said  # noqa: E402

NOW = "2026-12-22T12:00:00"
CLOCKS = {  # WORKLOG_NOW: the same moment with its offset
    "2026-12-18T16:59:59": "2026-12-18T16:59:59-05:00", "2026-12-18T17:00:00": "2026-12-18T17:00:00-05:00",
    "2026-12-18T17:00:01": "2026-12-18T17:00:01-05:00", NOW: NOW + "-05:00",
    "2026-07-10T09:30:00": "2026-07-10T09:30:00-04:00",
}
REPORTS = {
    "no report": (), "the week before last": ("2026-12-11.md",), "last week": ("2026-12-11.md", "2026-12-18.md"),
    "a range and a draft only": ("2026-12-01--2026-12-15.md", "2026-12-25.draft.md"),
}
# Runs an entry point that must not open or list anything in the directory named first: status 99 when it does.
TRAPPED = """
import os, runpy, sys
closed = os.path.realpath(sys.argv[1])
def stop(event, arguments):
    if event in ("open", "os.listdir", "os.scandir") and isinstance(arguments[0], (str, bytes, os.PathLike)):
        path = os.path.realpath(os.fsdecode(arguments[0]))
        if path == closed or path.startswith(closed + os.sep):
            os._exit(99)
sys.addaudithook(stop)
sys.argv = sys.argv[2:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


class DatesCase(sessions.SessionCase):
    def setUp(self):
        super().setUp()
        work = (said("2026-12-15T10:00:00-05:00", "Tidy the loader"), answered("2026-12-15T10:01:00-05:00", "Tidy."))
        skipped = said("2026-12-15T10:02:00-05:00", kit.command_wrapper("worklog:skip", None))
        self.add_session("sess-work", *work, changed="2026-12-15T10:01:00-05:00")
        self.add_session("sess-skipped", *work, skipped, changed="2026-12-15T10:02:00-05:00")

    def dates(self, at=NOW):
        done = self.run_well("digest", "--dates", at=at)
        self.assertEqual(done.stderr, b"")
        return json.loads(done.stdout)

    def files(self):
        return {path: sched.described(path) for parent, directories, names in os.walk(self.root)
                for path in (os.path.join(parent, name) for name in directories + names)}


class ValuesTest(DatesCase):
    def test_it_prints_the_time_the_span_of_the_preview_and_last_week_and_no_other_key(self):
        self.assertEqual(self.dates(), {
            "now": "2026-12-22T12:00:00-05:00",
            "span": {"start": "2026-12-04T17:00:00-05:00", "end": "2026-12-22T12:00:00-05:00"},
            "last_week": {"from": "2026-12-11T17:00", "to": "2026-12-18T17:00",
                          "report_path": os.path.join(self.reports, "2026-12-18.md"), "report_exists": False}})

    def test_the_span_and_last_week_are_those_of_the_full_digest_at_the_same_moment(self):
        for name, reports in REPORTS.items():
            for report in reports:
                self.add_report(report)
            for at, now in CLOCKS.items():
                with self.subTest(reports=name, at=at):
                    dates, digest = self.dates(at), self.digest(at=at)

                    self.assertEqual(dates, {"now": now, "span": digest["span"], "last_week": digest["last_week"]})
            for report in reports:
                os.remove(os.path.join(self.reports, report))

    def test_an_existing_report_of_last_week_is_named_as_existing(self):
        self.add_report("2026-12-18.md")

        self.assertIs(self.dates()["last_week"]["report_exists"], True)


class NoSideEffectTest(DatesCase):
    def run_trapped(self, option):
        env = dict(os.environ, TZ=sessions.EASTERN, WORKLOG_NOW=NOW)
        projects = os.path.join(self.claude_home, "projects")
        return subprocess.run([sys.executable, "-c", TRAPPED, projects, kit.ENTRY_PATH, "digest", option],
                              capture_output=True, env=env, cwd=self.root, timeout=120)

    def test_no_transcript_is_opened_and_no_folder_of_transcripts_is_listed(self):
        self.assertEqual(self.run_trapped("--json").returncode, 99, "the trap does not see the full digest")

        done = self.run_trapped("--dates")

        self.assertEqual((done.returncode, done.stderr), (0, b""))
        self.assertEqual(json.loads(done.stdout), self.dates())

    def test_the_dates_are_the_same_without_any_folder_of_transcripts(self):
        wanted = self.dates()
        self.use_env(CLAUDE_HOME=os.path.join(self.root, "missing"))

        self.assertEqual(self.dates(), wanted)

    def test_nothing_is_written_not_even_a_data_directory_or_a_log_line_about_a_skipped_session(self):
        self.use_env(WORKLOG_HOME=os.path.join(self.root, "missing", "data"))
        before = self.files()

        self.dates()

        self.assertEqual(self.files(), before)


class OutdatedLinkTest(refresh.RefreshCase):
    def test_a_link_that_the_full_digest_would_move_stays_and_nothing_is_logged(self):
        world = self.prepare(self.world())
        world.set_link(self.add_target(world, "1.0.0"))
        before = world.snapshot()

        done = world.run("digest", "--dates", entry=world.entry)

        self.assertEqual((done.status, done.err), (0, ""))
        self.assertEqual(world.snapshot(), before)


class UsageTest(DatesCase):
    def test_it_is_a_usage_error_together_with_json_from_or_to(self):
        for other in (("--json",), ("--from", "2026-12-01"), ("--to", "2026-12-15"),
                      ("--from", "2026-12-01", "--to", "2026-12-15")):
            for options in (("--dates",) + other, other + ("--dates",)):
                with self.subTest(options):
                    done = self.run_entry("digest", *options, at=NOW)

                    self.assertEqual((done.returncode, done.stdout), (2, b""), done.stderr[-400:])
                    reason = done.stderr.decode("utf-8").splitlines()[-1]
                    self.assertNotIn("unrecognized", reason)
                    self.assertRegex(reason, "|".join(option for option in other if option.startswith("--")))


if __name__ == "__main__":
    unittest.main()
