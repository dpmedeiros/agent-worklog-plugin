"""`install` refuses before it writes or changes anything: one `worklog: ...` line, exit 1, the world as it was."""

import os
import re
import unittest

from wl_acc_schedule import BEGIN, END, FOREIGN_TARGETS, Machine, versioned_plugin
from wl_acc_support import AcceptanceCase, write_file

BLOCK = BEGIN + b"\n0 9 * * 1 /bin/true\n" + END + b"\n"
NO_VARIABLE = {"WORKLOG_CLAUDE_BIN": None}


class Refusals(AcceptanceCase):

    def assert_refused(self, m, run, *mentions):
        self.assertEqual(run.status, 1, run.stderr)
        self.assertEqual(run.stdout, "")
        self.assertRegex(run.stderr, r"\Aworklog: [^\n]+\n\Z", "one line, and not the usage text")
        self.assertNotIn("invalid choice", run.stderr)
        for mention in mentions:
            self.assertRegex(run.stderr, mention)
        self.assert_same_tree(run.before, run.after)
        self.assertEqual(run.changing_argv(), [])

    def test_a_model_binary_that_the_job_could_not_use(self):
        w = self.world()
        m = Machine(w)
        plain = write_file(os.path.join(w.run, "plain-file"), "#!/usr/bin/env node\n", 0o644)
        with self.subTest(case="claude on PATH is a shell script"):
            self.assert_refused(m, m.install("cron", env=NO_VARIABLE), w.model_bin, "--claude-bin")
        with self.subTest(case="not executable"):
            self.assert_refused(m, m.install("cron", "--claude-bin", plain), plain)
        with self.subTest(case="no claude anywhere"):
            os.remove(w.model_bin)
            self.assert_refused(m, m.install("cron", env=NO_VARIABLE), "claude")

    def test_a_damaged_config_file(self):
        for name, content in (("not JSON", '{"claude_bin": '), ("empty claude_bin", '{"claude_bin": ""}')):
            with self.subTest(config=name):
                m = Machine(self.world())
                write_file(m.config_json, content)
                self.assert_refused(m, m.install("cron"), re.escape(m.config_json))

    def test_a_home_directory_that_systemd_cannot_start_a_program_from(self):
        for character in "\"'\\":
            with self.subTest(character=character):
                w = self.world()
                w.home = os.path.join(w.run, f"home{character}x")
                m = Machine(w)
                self.assert_refused(m, m.install("systemd"), re.escape(m.link))

    def test_a_path_that_a_crontab_line_cannot_carry(self):
        cases = (("backslash in the link path", "home", "home\\x"), ("= in the link path", "home", "home=x"),
                 ("backslash in the data directory", "worklog", "data\\x"),
                 ("backslash in PATH", "model_bin", "model\\x"))
        for name, place, directory in cases:
            with self.subTest(case=name):
                w = self.world()
                path = os.path.join(w.run, directory)
                setattr(w, place, os.path.join(path, "claude") if place == "model_bin" else path)
                w.install_fake_model()
                m = Machine(w)
                self.assert_refused(m, m.install("cron"), re.escape(path))

    def test_a_claude_home_without_the_report_skill(self):
        m = Machine(self.world(skill=False))
        self.assert_refused(m, m.install("cron"), "CLAUDE_HOME|weekly-report")

    def test_something_else_at_the_link_path(self):
        w = self.world()
        tool = write_file(os.path.join(w.run, "other", "tool"), "someone's program\n", 0o755)
        with self.subTest(case="regular file"):
            m = Machine(w)
            write_file(m.link, "someone's file\n", 0o755)
            self.assert_refused(m, m.install("cron"), r"\.local/bin/worklog")
        with self.subTest(case="link to another program"):
            m.set_link(tool)
            self.assert_refused(m, m.install("cron"), r"\.local/bin/worklog")
        for name in FOREIGN_TARGETS:
            with self.subTest(case=name):
                m.set_link("/gone/" + name)
                self.assert_refused(m, m.install("cron"), r"\.local/bin/worklog")
        with self.subTest(case="directory"):
            os.remove(m.link)
            os.mkdir(m.link)
            self.assert_refused(m, m.install("cron"), r"\.local/bin/worklog")

    def test_an_entry_point_that_is_not_scripts_worklog(self):
        for name in ("tools/worklog", "myscripts/worklog", "scripts/worklog-old"):
            with self.subTest(entry=name):
                w = self.world()
                entry = versioned_plugin(w, "copy", "0.9.0")
                moved = os.path.join(os.path.dirname(os.path.dirname(entry)), name)
                os.makedirs(os.path.dirname(moved), exist_ok=True)
                os.rename(entry, moved)
                m = Machine(w, entry=moved)
                self.assert_refused(m, m.install("cron"), re.escape(moved))

    def test_a_job_of_another_scheduler(self):
        cases = (("launchd", "systemd", "launchd|LaunchAgents"), ("systemd", "cron", "systemd"),
                 ("cron", "launchd", "cron"))
        for existing, wanted, name in cases:
            with self.subTest(existing=existing, wanted=wanted):
                m = Machine(self.world())
                for path in m.definitions[existing]:
                    write_file(path, "an earlier definition\n")
                if existing == "cron":
                    m.set_table(BLOCK)
                self.assert_refused(m, m.install(wanted), name, "worklog uninstall")

    def test_a_scheduler_that_is_not_there(self):
        for scheduler, program in (("launchd", "launchctl"), ("systemd", "systemctl"), ("cron", "crontab")):
            with self.subTest(scheduler=scheduler):
                others = [name for name in ("launchctl", "systemctl", "crontab") if name != program]
                m = Machine(self.world(), others)
                self.assert_refused(m, m.install(scheduler), program)
        with self.subTest(scheduler="auto"):
            m = Machine(self.world(), ())
            self.assert_refused(m, m.run("install"), "scheduler|launch|systemd|cron")

    def test_a_crontab_that_cannot_be_read_or_understood(self):
        tables = (("BEGIN without END", b"0 1 * * * /bin/true\n" + BEGIN + b"\n0 9 * * 1 /bin/true\n"),
                  ("END without BEGIN", b"0 1 * * * /bin/true\n" + END + b"\n"),
                  ("two blocks", BLOCK + b"0 1 * * * /bin/true\n" + BLOCK))
        for name, table in tables:
            with self.subTest(case=name):
                m = Machine(self.world())
                m.set_table(table)
                self.assert_refused(m, m.install("cron"), "crontab|worklog-weekly")
        with self.subTest(case="unreadable"):
            m = Machine(self.world())
            m.set_table(b"0 1 * * * /bin/true\n")
            m.fail("crontab", "-l", "You (tester) are not allowed to use this program")
            self.assert_refused(m, m.install("cron"), "crontab")

    def test_a_path_with_a_newline(self):
        for scheduler in ("launchd", "systemd", "cron"):
            with self.subTest(scheduler=scheduler):
                w = self.world()
                m = Machine(w)
                run = m.install(scheduler, env={"WORKLOG_HOME": os.path.join(w.run, "two\nlines")})
                self.assert_refused(m, run, "newline")


if __name__ == "__main__":
    unittest.main()
