"""Notifications about a report, seen through the entry point.

When a report is ready or has failed, the first of `osascript` and `notify-send` that is on PATH is called once.
Whatever becomes of that call, the command's exit status, output and files stay those of a silenced run.

Safety: a real `osascript` or `notify-send` must never run. `use_tools` is the only place that enables notifications,
and it sets PATH to two new temporary directories and nothing else. The fakes name their interpreter by absolute path,
so they need no other directory. The session bus address leads nowhere too.
"""

import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract_kit as kit  # noqa: E402

FRIDAY = "2026-12-18"
CLOSED_AT = "2026-12-22T12:00:00"
READY = "The report for 2026-12-18 is ready."
FAILED = "The report for 2026-12-18 failed; a digest was saved instead."
PROGRAMS = ("osascript", "notify-send")
TIMEOUT_SECONDS = 15
TRANSCRIPT_MTIME = 1797242400


def arguments(program, message):
    """The exact arguments each program gets for a message."""
    if program == "osascript":
        return ["-e", 'display notification "%s" with title "Weekly report"' % message]
    return ["Weekly report", message]


class NotificationCase(kit.ContractCase):
    def use_tools(self, no_notify=None):
        """Enable notifications with a PATH of two new, empty directories that only this test fills.

        The directory for notify-send comes first, so the order of the directories cannot make osascript win."""
        self.tools = {name: tempfile.mkdtemp(prefix=name + "-", dir=self.root) for name in PROGRAMS}
        self.use_env(PATH=os.pathsep.join([self.tools["notify-send"], self.tools["osascript"]]),
                     WORKLOG_NO_NOTIFY=no_notify,
                     DBUS_SESSION_BUS_ADDRESS="unix:path=" + os.path.join(self.root, "no-bus"))

    def add_fake(self, name, exit_code=0):
        """A noisy fake, so that output which is not discarded shows up in the command's own."""
        return kit.FakeProgram(self.tools[name], name, stdout="noise\n", stderr="noise\n", exit_code=exit_code)

    def add_unstartable(self, name):
        """A program that is on PATH and executable but whose interpreter does not exist."""
        path = os.path.join(self.tools[name], name)
        kit.write_text(path, "#!%s\n" % os.path.join(self.root, "no-interpreter"))
        os.chmod(path, 0o755)

    def run_entry(self, *args):
        env = dict(os.environ, WORKLOG_NOW=CLOSED_AT)
        return subprocess.run([sys.executable, kit.ENTRY_PATH] + list(args), stdin=subprocess.DEVNULL,
                              capture_output=True, env=env, cwd=self.root, timeout=120)

    def set_session(self, is_there):
        """One transcript with work in the reported week, or none."""
        projects = os.path.join(self.claude_home, "projects")
        shutil.rmtree(projects, ignore_errors=True)
        if not is_there:
            return
        transcript = os.path.join(projects, "-work-demo", "sess-notify.jsonl")
        lines = [kit.user("Tidy the loader module"), kit.assistant("The loader module is tidy.")]
        kit.write_text(transcript, "".join(json.dumps(line) + "\n" for line in lines))
        os.utime(transcript, (TRANSCRIPT_MTIME, TRANSCRIPT_MTIME))

    def stored_files(self):
        """Every file in the data directory, the log included, as {relative path: text}."""
        paths = [os.path.join(parent, name) for parent, _, names in os.walk(self.worklog_home) for name in names]
        return {os.path.relpath(path, self.worklog_home): kit.read_text(path) for path in paths}

    def printed_path(self, name):
        """What a command that wrote this report prints, in bytes."""
        return os.fsencode(os.path.join(self.worklog_home, "reports", name) + "\n")

    def report(self, message=READY):
        """(exit status, stdout, stderr, stored files) of a scheduled run that starts with an empty data directory.

        Without a session the report is ready and needs no model. With one it fails before the model is called,
        because the temporary CLAUDE_HOME holds no report rules."""
        shutil.rmtree(self.worklog_home, ignore_errors=True)
        self.set_session(message == FAILED)

        done = self.run_entry("weekly")

        files = self.stored_files()
        wanted = (1, ".digest.md") if message == FAILED else (0, ".md")
        self.assertEqual(done.returncode, wanted[0], done.stderr[-400:])
        self.assertIn(os.path.join("reports", FRIDAY + wanted[1]), files)
        self.assertEqual(done.stdout, b"" if message == FAILED else self.printed_path(FRIDAY + ".md"))
        return done.returncode, done.stdout, done.stderr, files

    def silenced_report(self, message=READY):
        self.use_tools(no_notify="1")
        return self.report(message)

    def assert_called_once(self, fake, name, message):
        self.assertEqual([call["argv"] for call in fake.calls()], [arguments(name, message)], "calls of %s" % name)


class ReportNotificationTest(NotificationCase):
    def assert_the_only_program_is_told(self, name):
        for message in (READY, FAILED):
            with self.subTest(message=message):
                self.use_tools()
                fake = self.add_fake(name)

                self.report(message)

                self.assert_called_once(fake, name, message)

    def test_osascript_alone_is_told_that_a_report_is_ready_or_failed(self):
        self.assert_the_only_program_is_told("osascript")

    def test_notify_send_alone_is_told_that_a_report_is_ready_or_failed(self):
        self.assert_the_only_program_is_told("notify-send")

    def test_with_both_on_path_only_osascript_is_called_even_when_it_fails(self):
        for exit_code in (0, 3):
            with self.subTest(exit_code=exit_code):
                self.use_tools()
                osascript, notify_send = self.add_fake("osascript", exit_code), self.add_fake("notify-send")

                self.report()

                self.assert_called_once(osascript, "osascript", READY)
                self.assertEqual(notify_send.calls(), [])

    def test_an_osascript_that_cannot_be_started_is_not_replaced_by_notify_send(self):
        self.use_tools()
        self.add_unstartable("osascript")
        notify_send = self.add_fake("notify-send")

        self.report()

        self.assertEqual(notify_send.calls(), [])

    def test_an_osascript_file_that_is_not_executable_is_not_found_so_notify_send_is_called(self):
        self.use_tools()
        os.chmod(self.add_fake("osascript").path, 0o644)
        notify_send = self.add_fake("notify-send")

        self.report()

        self.assert_called_once(notify_send, "notify-send", READY)


class RequestedReportTest(NotificationCase):
    """`report` on request, for the preview and for a range, with a model that writes a report or fails."""

    REASON = "no model today"
    REQUESTS = {  # the options, the dates a message names and the digest a failed run saves
        "preview": ((), ("2026-12-25",), "2026-12-25.draft.digest.md"),
        "range": (("--from", "2026-12-01", "--to", "2026-12-15"), ("2026-12-01", "2026-12-15"),
                  "2026-12-01--2026-12-15.digest.md"),
    }

    def run_with_model(self, *command, report, exit_code):
        """Run the command with work to report; returns what it did and the messages it showed.

        It prints the path of the file `report`, or nothing when the model fails."""
        self.use_tools()
        notifier = self.add_fake("notify-send")
        shutil.rmtree(self.worklog_home, ignore_errors=True)
        self.set_session(True)
        # An older transcript, so that a range does not also say how far back the transcripts go.
        older = os.path.join(self.claude_home, "projects", "-tmp-demo", "sess-older.jsonl")
        kit.write_text(older, "{}\n")
        os.utime(older, (TRANSCRIPT_MTIME - 30 * 86400, TRANSCRIPT_MTIME - 30 * 86400))
        kit.write_text(os.path.join(self.claude_home, "skills", "weekly-report", "SKILL.md"), "# Rules\n")
        model = kit.FakeProgram(tempfile.mkdtemp(dir=self.root), "model", stdout="- Tidied the loader\n",
                                stderr=self.REASON + "\n", exit_code=exit_code)
        os.environ["WORKLOG_CLAUDE_BIN"] = model.path

        done = self.run_entry(*command)

        wanted = (1, b"") if exit_code else (0, self.printed_path(report))
        self.assertEqual((done.returncode, done.stdout), wanted, done.stderr[-400:])
        self.assertEqual(len(model.calls()), 1)
        return done, [call["argv"][-1] for call in notifier.calls()]

    def test_one_notification_names_the_friday_or_the_range_in_plain_words(self):
        for name, (options, dates, digest) in self.REQUESTS.items():
            report = digest.replace(".digest.md", ".md")
            for exit_code, outcome in ((0, "ready"), (3, "failed")):
                with self.subTest(request=name, outcome=outcome):
                    _done, messages = self.run_with_model("report", *options, report=report, exit_code=exit_code)

                    self.assertEqual(len(messages), 1, messages)
                    for word in dates + (outcome,):
                        self.assertIn(word, messages[0])
                    self.assertNotRegex(messages[0], r"\.draft|--")

    def test_a_failed_model_run_prints_one_line_with_the_reason_and_the_path_of_the_digest(self):
        for name, (options, _dates, digest) in self.REQUESTS.items():
            with self.subTest(request=name):
                done, _messages = self.run_with_model("report", *options, report=None, exit_code=3)

                path = os.path.join(self.worklog_home, "reports", digest)
                self.assertTrue(os.path.isfile(path), path)
                self.assertRegex(done.stderr.decode("utf-8"), r"\Aworklog: [^\n]+\n\Z")
                self.assertIn(self.REASON, done.stderr.decode("utf-8"))
                self.assertIn(path, done.stderr.decode("utf-8"))

    def test_the_scheduled_job_prints_at_most_the_path_of_its_report(self):
        for exit_code in (0, 3):
            with self.subTest(exit_code=exit_code):
                done, _messages = self.run_with_model("weekly", report=FRIDAY + ".md", exit_code=exit_code)
                self.assertEqual(done.stderr, b"")


class UnaffectedCommandTest(NotificationCase):
    def test_a_program_that_prints_and_fails_changes_nothing_about_the_command(self):
        for message in (READY, FAILED):
            silenced = self.silenced_report(message)
            for name in PROGRAMS:
                with self.subTest(program=name, message=message):
                    self.use_tools()
                    fake = self.add_fake(name, exit_code=3)

                    outcome = self.report(message)

                    self.assert_called_once(fake, name, message)
                    self.assertEqual(outcome, silenced)

    def test_a_program_that_cannot_be_started_changes_nothing_about_the_command(self):
        silenced = self.silenced_report()
        for name in PROGRAMS:
            with self.subTest(program=name):
                self.use_tools()
                self.add_unstartable(name)

                self.assertEqual(self.report(), silenced)

    def test_with_neither_program_on_path_nothing_happens(self):
        silenced = self.silenced_report()
        self.use_tools()

        self.assertEqual(self.report(), silenced)


class SilencingTest(NotificationCase):
    def calls_with(self, name, value):
        self.use_tools(no_notify=value)
        fake = self.add_fake(name)
        self.report()
        return len(fake.calls())

    def test_any_value_but_empty_or_zero_silences_both_programs(self):
        for name in PROGRAMS:
            for value in ("1", "no"):
                with self.subTest(program=name, value=value):
                    self.assertEqual(self.calls_with(name, value), 0)

    def test_an_empty_value_or_zero_silences_neither_program(self):
        for name in PROGRAMS:
            for value in ("", "0"):
                with self.subTest(program=name, value=value):
                    self.assertEqual(self.calls_with(name, value), 1, "calls of %s" % name)


class NotifyInProcessTest(NotificationCase):
    """What a child process cannot show cheaply: a timeout and another platform. Calls `core.notify(message)`."""

    def test_a_program_that_times_out_after_15_seconds_is_ignored_and_no_other_is_tried(self):
        for present, chosen in ((PROGRAMS, "osascript"), (("notify-send",), "notify-send")):
            with self.subTest(present=present):
                self.use_tools()
                for name in present:
                    self.add_fake(name)
                notify = self.core_attr("notify")

                with mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired(chosen, 15)) as run:
                    notify(READY)

                called = [(os.path.basename(call[0][0][0]), call[1].get("timeout")) for call in run.call_args_list]
                self.assertEqual(called, [(chosen, TIMEOUT_SECONDS)])

    def test_the_platform_does_not_decide_which_program_is_called(self):
        for system in ("Darwin", "Linux"):
            for name in PROGRAMS:
                with self.subTest(system=system, program=name):
                    self.use_tools()
                    fake = self.add_fake(name)
                    notify = self.core_attr("notify")

                    with mock.patch.object(sys, "platform", system.lower()), \
                            mock.patch.object(platform, "system", return_value=system):
                        notify(READY)

                    self.assert_called_once(fake, name, READY)


if __name__ == "__main__":
    unittest.main()
