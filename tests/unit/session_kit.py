"""Synthetic transcripts and runs of the entry point, for the tests of what a report covers.

A report reads the transcripts under `$CLAUDE_HOME/projects`. These helpers write such transcripts, run
`scripts/worklog` as a child process with a fixed clock (`WORKLOG_NOW`) and a fixed time zone, and read what it printed
and wrote.

Moments are ISO texts with an explicit offset, such as `2026-12-18T17:00:00-05:00`, so no expected value depends on the
code under test or on the machine's own zone.
"""

import datetime
import json
import os
import re
import subprocess
import sys

import contract_kit as kit

# US Eastern time as a POSIX rule, so the tests need no time zone database. In 2026 daylight saving starts on March 8
# and ends on November 1.
EASTERN = "EST5EDT,M3.2.0,M11.1.0"
PROJECT = "-work-demo"
REPORT_TEXT = "- Tidied the loader module\n"
DIGEST_KEYS = {
    "span", "report_path", "report_exists", "oldest_available", "skipped_sessions", "sessions",
}


def moment(text):
    return datetime.datetime.fromisoformat(text)


def stamp(text):
    """The moment as Claude Code stamps an entry: UTC with milliseconds and a Z."""
    return moment(text).astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def said(when, text, **fields):
    """A user entry; `when` is None for an entry without a timestamp."""
    return kit.user(text, timestamp=kit.ABSENT if when is None else stamp(when), **fields)


def answered(when, content, **fields):
    return kit.assistant(content, timestamp=kit.ABSENT if when is None else stamp(when), **fields)


class SessionCase(kit.ContractCase):
    """A CLAUDE_HOME with report rules and the transcripts a test adds, and a model that writes a valid report."""

    def setUp(self):
        super().setUp()
        kit.write_text(os.path.join(self.claude_home, "skills", "weekly-report", "SKILL.md"), "# Rules\n\nBe brief.\n")
        self.model = kit.FakeProgram(self.bin_dir, "fake-model", stdout=REPORT_TEXT)
        self.reports = os.path.join(self.worklog_home, "reports")
        self.log = os.path.join(self.worklog_home, "logs", "worklog.log")

    def add_session(self, session_id, *lines, changed, project=PROJECT):
        """Write a transcript whose file was last changed at the moment `changed`; returns its path."""
        path = os.path.join(self.claude_home, "projects", project, session_id + ".jsonl")
        kit.write_text(path, "".join(json.dumps(line) + "\n" for line in lines))
        seconds = moment(changed).timestamp()
        os.utime(path, (seconds, seconds))
        return path

    def add_report(self, name, text="- An earlier report\n"):
        kit.write_text(os.path.join(self.reports, name), text)

    def report_names(self):
        return sorted(os.listdir(self.reports)) if os.path.isdir(self.reports) else []

    def report_text(self, name):
        self.assertIn(name, self.report_names())
        return kit.read_text(os.path.join(self.reports, name))

    def log_lines(self):
        return kit.read_text(self.log).splitlines() if os.path.exists(self.log) else []

    def run_entry(self, *args, at, stdin=b""):
        env = dict(os.environ, TZ=EASTERN, WORKLOG_NOW=at, WORKLOG_CLAUDE_BIN=self.model.path)
        return subprocess.run([sys.executable, kit.ENTRY_PATH] + list(args), input=stdin, capture_output=True, env=env,
                              cwd=self.root, timeout=120)

    def run_well(self, *args, at, stdin=b""):
        done = self.run_entry(*args, at=at, stdin=stdin)
        self.assertEqual(done.returncode, 0, done.stderr[-400:])
        return done

    def digest(self, *args, at):
        """The document of `digest --json`; a missing key is a failure, not an error of the test."""
        document = json.loads(self.run_well("digest", "--json", *args, at=at).stdout)
        self.assertEqual(DIGEST_KEYS - set(document), set(), "keys missing in the output of digest --json")
        return document

    def span(self, *args, at):
        span = self.digest(*args, at=at)["span"]
        return span["start"], span["end"]

    def prompts(self, *args, at):
        """{session id: prompts} of the sessions the digest lists."""
        return {session["session_id"]: session["prompts"] for session in self.digest(*args, at=at)["sessions"]}

    def scheduled_prompts(self, at):
        """The prompts in the digest that a scheduled run hands to the model, which it must start exactly once."""
        before = len(self.model.calls())
        self.run_well("weekly", at=at)
        calls = self.model.calls()[before:]
        self.assertEqual(len(calls), 1, "expected one model run")
        return re.findall(r"^    - (.*)$", calls[0]["stdin"], re.MULTILINE)
