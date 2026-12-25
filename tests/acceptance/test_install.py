"""`install`: what it writes, which scheduler calls it makes, and that running it again repairs and changes nothing.

The definitions are read as their scheduler reads them (plistlib, the unit file rules, a crontab line), so the tests
fix what the job gets and not how the file is spelled.
"""

import json
import os
import platform
import pwd
import re
import unittest

from wl_acc_schedule import (CRON_TIMES, LABEL, Machine, SCHEDULERS, SLOTS, calendar_slot, read_bytes, unit_command,
                             unit_environment, values_of, versioned_plugin)
from wl_acc_support import AcceptanceCase, make_private_dirs, make_record, record_relpath, write_file

AWKWARD = "a b%h\"q'$HOME\\n"  # each character is special to a unit file, a shell or cron
AWKWARD_PROGRAM = "a b%h$HOME"  # systemd refuses quotes and backslashes in the path of the program itself


class InstallCase(AcceptanceCase):

    def assert_installed(self, run):
        self.assertEqual((run.status, run.stderr), (0, ""))


class Definitions(InstallCase):

    def assert_common_results(self, m, run, scheduler, definition):
        """The link, the data directory, the calls in order after the files, and the printed summary."""
        w = m.w
        self.assert_installed(run)
        self.assertEqual(os.readlink(m.link), os.path.realpath(m.entry))
        self.assertEqual(json.loads(read_bytes(m.config_json)), {"claude_bin": w.model_bin})
        self.assertEqual(run.after["worklog/config.json"].mode, 0o600)
        self.assertEqual(run.after["worklog/logs"].mode, 0o700)

        self.assertEqual(run.changing_argv(), m.load_calls(scheduler))
        expected = {m.config_json, m.logs, m.link, *m.definitions[scheduler]}
        self.assertEqual(set(run.changing()[0].sees), expected, "everything is written before the first changing call")
        for text in (scheduler, definition, m.link, w.worklog, w.model_bin, "WORKLOG_CLAUDE_BIN"):
            self.assertIn(text, run.stdout)
        self.assertEqual([line for line in run.stdout.splitlines() if line.startswith("config: ")],
                         ["config: " + m.config_json])

    def test_launchd_gets_a_plist_with_the_job_and_loads_it(self):
        m = Machine(self.world())
        run = m.install("launchd")
        self.assert_common_results(m, run, "launchd", m.plist)

        job = m.read_plist()
        self.assertEqual(job["Label"], LABEL)
        self.assertEqual(job["ProgramArguments"], m.job_command())
        self.assertIs(job["RunAtLoad"], True)
        slots = [(slot.pop("Weekday"), slot.pop("Hour"), slot.pop("Minute")) for slot in job["StartCalendarInterval"]]
        self.assertEqual(sorted(slots), SLOTS)
        self.assertEqual([slot for slot in job["StartCalendarInterval"] if slot], [], "no other calendar key")
        variables = job["EnvironmentVariables"]
        login = {variables.pop("USER"), variables.pop("LOGNAME")}
        self.assertEqual(login, {pwd.getpwuid(os.getuid()).pw_name})
        self.assertEqual(variables, dict(m.job_environment(), HOME=m.w.home), "and no CLAUDE_HOME")
        self.assertEqual(job["StandardOutPath"], os.path.join(m.logs, "launchd.out.log"))
        self.assertEqual(job["StandardErrorPath"], os.path.join(m.logs, "launchd.err.log"))

    def test_systemd_gets_a_service_and_a_persistent_timer_and_enables_the_timer(self):
        m = Machine(self.world())
        run = m.install("systemd")
        self.assert_common_results(m, run, "systemd", "worklog-weekly")

        service, timer = m.read_units()
        self.assertEqual(values_of(service, "Service", "Type"), ["oneshot"])
        self.assertEqual(unit_command(service), m.job_command())
        self.assertEqual(unit_environment(service), m.job_environment())
        self.assertEqual([key for _section, key, _value in service if key in ("TimeoutStartSec", "Restart")], [])
        self.assertEqual(sorted(map(calendar_slot, values_of(timer, "Timer", "OnCalendar"))), SLOTS)
        self.assertIn(values_of(timer, "Timer", "Persistent"), (["true"], ["yes"]))
        self.assertEqual(values_of(timer, "Install", "WantedBy"), ["timers.target"])

    def test_cron_gets_one_block_with_the_job_at_every_time_and_at_boot(self):
        m = Machine(self.world())
        run = m.install("cron")
        self.assert_common_results(m, run, "cron", "crontab")

        outside, lines = m.cron_block()
        self.assertEqual(outside, b"")
        self.assertEqual(sorted(line.time for line in lines), CRON_TIMES)
        for line in lines:
            self.assertEqual(line.command, m.job_command())
            self.assertEqual(line.environment, m.job_environment())
            self.assertEqual(line.redirect, ">>" + os.path.join(m.logs, "cron.log") + "2>&1")
        self.assertEqual({call.lc_all for call in run.calls if call.argv == ["crontab", "-l"]}, {"C"})

    def test_the_summary_names_the_times_and_says_that_monday_and_tuesday_only_catch_up(self):
        for scheduler in SCHEDULERS:
            with self.subTest(scheduler=scheduler):
                run = Machine(self.world()).install(scheduler)
                self.assert_installed(run)
                lines = [line for line in run.stdout.splitlines() if line.startswith("schedule: ")]
                self.assertEqual(len(lines), 1, run.stdout)
                for time in ("Friday 17:05", "Monday 09:00", "Tuesday 09:00"):
                    self.assertIn(time, lines[0])
                self.assertRegex(lines[0], r"(?i)\bonly (if|when)\b.*\b(missing|not exist|no report)\b")
                self.assertNotRegex(run.stdout, r"\bSat(urday)?\b")

    def test_awkward_paths_reach_the_systemd_job_unchanged_from_the_default_unit_directory(self):
        for name, xdg_config_home in (("unset", None), ("relative", "relative")):
            with self.subTest(xdg_config_home=name):
                w = self.world(model=False)
                w.home = os.path.join(w.run, "home " + AWKWARD_PROGRAM)
                w.worklog = os.path.join(w.run, "data " + AWKWARD)
                w.model_bin = os.path.join(w.run, "model " + AWKWARD, "claude")
                w.install_fake_model(w.model_bin)
                m = Machine(w)
                m.use_unit_directory(os.path.join(w.home, ".config", "systemd", "user"))
                self.assert_installed(m.install("systemd", env={"XDG_CONFIG_HOME": xdg_config_home}))
                service, _timer = m.read_units()
                self.assertEqual(unit_command(service), m.job_command())
                self.assertEqual(unit_environment(service), m.job_environment())


class Choices(InstallCase):

    def test_auto_takes_launchd_on_darwin_else_a_working_systemd_else_cron(self):
        darwin = platform.system() == "Darwin"
        cases = (("systemd works", ("launchctl", "systemctl", "crontab"), False, "systemd"),
                 ("systemd does not answer", ("launchctl", "systemctl", "crontab"), True, "cron"),
                 ("no systemd", ("launchctl", "crontab"), False, "cron"))
        for name, programs, broken, expected in cases:
            with self.subTest(case=name):
                m = Machine(self.world(), programs)
                if broken:
                    m.fail("systemctl", "show-environment", "Failed to connect to bus")
                run = m.run("install")
                self.assert_installed(run)
                self.assertEqual(run.changing_argv(), m.load_calls("launchd" if darwin else expected))

    def test_a_crontab_that_cannot_be_read_does_not_stop_a_systemd_install(self):
        m = Machine(self.world())
        m.fail("crontab", "-l", "You (tester) are not allowed to use this program")
        run = m.install("systemd")
        self.assertEqual(run.status, 0, run.stderr)
        self.assertEqual(run.changing_argv(), m.load_calls("systemd"))

    def test_the_model_binary_is_the_option_then_the_variable_then_claude_on_path_saved_as_found(self):
        w = self.world()
        m = Machine(w)
        chosen = os.path.join(w.cwd, "tools", "my-model")
        w.install_fake_model(chosen)
        versioned = write_file(os.path.join(w.run, "versions", "claude-1.js"), "#!/usr/bin/env node\n", 0o755)
        on_path = os.path.join(w.base, "node-bin", "claude")
        os.makedirs(os.path.dirname(on_path))
        os.symlink(versioned, on_path)
        path = os.pathsep.join([w.python_shim(), os.path.dirname(on_path), w.bin, w.tools_dir()])
        cases = (("option, relative", ("--claude-bin", "tools/my-model"), {}, chosen),
                 ("variable", (), {"PATH": path}, w.model_bin),
                 ("PATH, a symlink to a node script", (), {"PATH": path, "WORKLOG_CLAUDE_BIN": None}, on_path))
        for name, args, env, expected in cases:
            with self.subTest(source=name):
                write_file(m.config_json, '{"kept": {"by": "someone"}, "claude_bin": "/old"}', 0o644)
                self.assert_installed(m.install("launchd", *args, env=env))
                self.assertEqual(json.loads(read_bytes(m.config_json)),
                                 {"kept": {"by": "someone"}, "claude_bin": expected})
                self.assertEqual(os.stat(m.config_json).st_mode & 0o777, 0o600)
                self.assertEqual(m.read_plist()["EnvironmentVariables"]["PATH"], m.job_environment(expected)["PATH"])

    def test_the_link_moves_to_the_running_entry_point_whatever_version_it_named(self):
        w = self.world()
        m = Machine(w, entry=versioned_plugin(w, "old", "0.9.0"))
        newer = versioned_plugin(w, "new", "0.10.0")
        started_as = os.path.join(w.base, "started-as")
        os.symlink(m.entry, started_as)
        for name, target in (("newer", newer), ("gone", "/gone/scripts/worklog")):
            with self.subTest(target=name):
                m.set_link(target)
                self.assert_installed(m.install("cron", entry=started_as))
                self.assertEqual(os.readlink(m.link), m.entry)

    def test_reports_or_records_in_the_default_data_directory_give_one_warning_that_names_both(self):
        """The marks are the reports, so a job on another directory would start over."""
        cases = {"records": True, "reports": True, "reports and records": True, "neither": False}
        for name, warns in cases.items():
            with self.subTest(default_holds=name):
                w = self.world()
                m = Machine(w)
                default = os.path.join(w.home, ".local", "share", "worklog")
                make_private_dirs(default, w.run)
                record = make_record(w.tz, "earlier", "2026-12-17T09:00:00", "2026-12-17T10:00:00")
                for kind, relative, content in (("records", record_relpath(record), json.dumps(record)),
                                                ("reports", "reports/2026-12-18.md", "- Earlier.\n")):
                    if kind in name:
                        write_file(os.path.join(default, relative), content)
                run = m.install("cron")
                self.assertEqual(run.status, 0, run.stderr)
                self.assertEqual(len(run.stderr.splitlines()), 1 if warns else 0, run.stderr)
                if warns:
                    self.assertIn(default, run.stderr)
                    self.assertIn(w.worklog, run.stderr)


class Repetition(InstallCase):

    def test_a_second_install_leaves_identical_files_and_one_job(self):
        for scheduler in SCHEDULERS:
            with self.subTest(scheduler=scheduler):
                m = Machine(self.world())
                self.assert_installed(m.install(scheduler))
                again = m.install(scheduler, entry=m.link)  # the way a user starts it from now on
                self.assert_installed(again)
                self.assert_same_tree(again.before, again.after)
                self.assertEqual(again.changing_argv(), m.load_calls(scheduler))

    def test_a_failed_scheduler_call_is_reported_and_the_next_install_repairs_it(self):
        for scheduler, program, argument in (("launchd", "launchctl", "bootstrap"), ("systemd", "systemctl", "enable"),
                                             ("cron", "crontab", "-")):
            with self.subTest(scheduler=scheduler):
                m = Machine(self.world())
                failure = m.fail(program, argument)
                run = m.install(scheduler)
                self.assertEqual(run.status, 1)
                self.assertRegex(run.stderr, re.escape(program))
                self.assertNotIn("usage:", run.stderr)
                for path in (m.config_json, m.link, *m.definitions[scheduler]):
                    self.assertTrue(os.path.lexists(path), f"{path} stays")

                os.remove(failure)
                repaired = m.install(scheduler)
                self.assert_installed(repaired)
                self.assertEqual(repaired.changing_argv(), m.load_calls(scheduler))


if __name__ == "__main__":
    unittest.main()
