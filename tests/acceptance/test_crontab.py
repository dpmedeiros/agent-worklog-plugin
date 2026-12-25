"""The crontab belongs to the user: other lines survive byte for byte, and the installed line really runs the job."""

import os
import subprocess
import unittest

from test_diff_report import PLUGIN_RULES, relocated_plugin
from wl_acc_schedule import BEGIN, END, Machine, as_cron_passes_it, read_bytes
from wl_acc_support import AcceptanceCase, FRIDAYS, NOW

LAST = FRIDAYS["last"]
# A `\%`, trailing spaces, a carriage return, bytes that are not UTF-8, and characters that str.splitlines splits at.
HEAD = b"# my jobs\nMAILTO=\"\"\n*/5 * * * * date +\\%F  \r\n# \xff\xfe \x0b\x0c\x1c \xc2\x85 \xe2\x80\xa8 end\n\n"
TAIL = b"0 1 * * * /bin/true"
OLD_BLOCK = BEGIN + b"\n1 2 3 4 5 /old/job\n" + END + b"\n"


class ForeignLines(AcceptanceCase):

    def test_other_lines_survive_install_and_uninstall_byte_for_byte(self):
        cases = (("final newline", HEAD, HEAD), ("no final newline", HEAD + TAIL, HEAD + TAIL),
                 ("an older block in the middle", HEAD + OLD_BLOCK + TAIL + b"\n", HEAD + TAIL + b"\n"))
        for name, table, foreign in cases:
            with self.subTest(table=name):
                # A last line without a newline has to get one before another line can follow it.
                allowed = (foreign, foreign if foreign.endswith(b"\n") else foreign + b"\n")
                m = Machine(self.world())
                m.set_table(table)
                run = m.install("cron")
                self.assertEqual((run.status, run.stderr), (0, ""))
                outside, lines = m.cron_block()
                self.assertIn(outside, allowed)
                self.assertEqual(len(lines), 4)
                self.assertNotIn(b"/old/job", read_bytes(m.table))

                run = m.run("uninstall")
                self.assertEqual((run.status, run.stderr), (0, ""))
                self.assertIn(read_bytes(m.table), allowed)

    def test_uninstall_does_not_write_a_crontab_without_a_whole_block_or_one_it_cannot_read(self):
        half = HEAD + END + b"\n" + TAIL
        cases = (("no block", HEAD + TAIL, None, 0), ("unreadable", HEAD + TAIL, "permission denied", 1),
                 ("END without BEGIN", half, None, 1))
        for name, table, failure, status in cases:
            with self.subTest(crontab=name):
                m = Machine(self.world())
                m.set_table(table)
                m.set_link("/gone/scripts/worklog")
                if failure:
                    m.fail("crontab", "-l", failure)
                run = m.run("uninstall")
                self.assertEqual(run.status, status, run.stderr)
                self.assertNotIn(["crontab", "-"], run.changing_argv())
                self.assertEqual(read_bytes(m.table), table)
                self.assertFalse(os.path.lexists(m.link), "the other parts are still done")
                self.assertEqual("crontab" in run.stderr, status == 1, run.stderr)

    def test_an_edit_made_after_the_first_read_is_kept(self):
        added = b"7 7 * * * /added/meanwhile\n"
        m = Machine(self.world())
        m.set_table(HEAD)
        m.after_next_read(added=added)
        run = m.install("cron")
        self.assertEqual((run.status, run.stderr), (0, ""))
        outside, lines = m.cron_block()
        self.assertEqual((outside, len(lines)), (HEAD + added, 4))
        self.assertEqual([call.argv for call in run.calls[-2:]], [["crontab", "-l"], ["crontab", "-"]])

    def test_a_second_read_that_fails_or_shows_a_broken_block_stops_the_write(self):
        half = BEGIN + b"\n1 2 3 4 5 /half/job\n"
        for name, change, table in (("fails", {"failure": "permission denied"}, HEAD),
                                    ("broken block", {"added": half}, HEAD + half)):
            with self.subTest(second_read=name):
                m = Machine(self.world())
                m.set_table(HEAD)
                m.after_next_read(**change)
                run = m.install("cron")
                self.assertEqual(run.status, 1)
                self.assertRegex(run.stderr, r"\Aworklog: [^\n]*crontab[^\n]*\n\Z")
                self.assertNotIn(["crontab", "-"], run.changing_argv())
                self.assertEqual(read_bytes(m.table), table)
                self.assertTrue(os.path.lexists(m.link), "what was written before stays")


class InstalledJob(AcceptanceCase):

    def run_as_cron_does(self, m, line, variant):
        """Run the command through /bin/sh with cron's small environment. The variables that silence notifications
        and fix the clock are the harness's own; the line is refused unless it only starts the world's own link."""
        self.assertEqual(line.command, m.job_command())
        self.assertEqual(sorted(line.environment), ["PATH", "WORKLOG_HOME"])
        env = {"PATH": "/usr/bin:/bin", "HOME": m.w.home, "SHELL": "/bin/sh", "TZ": m.w.tz, "WORKLOG_NOW": NOW,
               "WORKLOG_NO_NOTIFY": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        return subprocess.run(["/bin/sh", "-c", line.shell_commands[variant]], env=env, cwd=m.w.home,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)

    def installed_machine(self):
        w = self.world(model=False)
        w.worklog = os.path.join(w.run, "my 100%% data \"5%\" it's%'$HOME")
        w.model_bin = os.path.join(w.run, "model '%s", "claude")
        w.install_fake_model(w.model_bin)
        w.projects = os.path.join(w.home, ".claude", "projects")  # the job's environment names no CLAUDE_HOME
        w.add_transcript("-work-alpha", "job-1", w.transcript().user("Build the exporter", "2026-12-17T09:00:00"),
                         "2026-12-17T10:00:00")
        entry, _rules = relocated_plugin(w, PLUGIN_RULES)
        m = Machine(w, entry=entry)
        run = m.install("cron")
        self.assertEqual((run.status, run.stderr), (0, ""))
        return m

    def test_the_cron_line_makes_the_report_from_a_data_path_full_of_special_characters(self):
        for variant in as_cron_passes_it(""):
            with self.subTest(cron=variant):
                m = self.installed_machine()
                _outside, lines = m.cron_block()
                self.assertEqual(len({line.shell_commands[variant] for line in lines}), 1, "one command at every time")
                done = self.run_as_cron_does(m, lines[0], variant)
                self.assert_reported(m, done)

    def assert_reported(self, m, done):
        w = m.w
        log = os.path.join(m.logs, "cron.log")
        self.assertTrue(os.path.isfile(log), done.stderr)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, b"", b""), read_bytes(log))
        report = os.path.join(w.worklog, "reports", LAST + ".md")
        self.assertEqual(read_bytes(report), b"- Shipped the planned reporting work.\n")
        self.assertIn(b"Build the exporter", read_bytes(os.path.join(w.capture, "call-1.stdin")))
        environment = read_bytes(os.path.join(w.capture, "call-1.env")).decode().splitlines()
        for name, value in m.job_environment().items():
            self.assertIn(f"{name}={value}", environment)
        self.assertEqual([line for line in environment if line.startswith(("CLAUDE_HOME=", "WORKLOG_CLAUDE_BIN="))], [])


if __name__ == "__main__":
    unittest.main()
