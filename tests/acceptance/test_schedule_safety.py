"""The scheduling harness itself: the guard that keeps every command away from the real scheduler and link, the fake
schedulers, and the readers of the definitions. The program under test is not run."""

import os
import shutil
import subprocess
import unittest

from wl_acc_schedule import (BEGIN, Call, CronLine, END, Machine, calendar_slot, split_table,
                             unit_command, unit_environment, unit_settings)
from wl_acc_support import (AcceptanceCase, GUARDED_COMMANDS, LINKING_COMMANDS, SCHEDULER_PROGRAMS, Step,
                            plugin_launch)


class SchedulingGuard(AcceptanceCase):

    def test_a_guarded_command_is_refused_when_anything_it_could_change_is_outside_the_world(self):
        w = self.world()
        Machine(w)
        os.symlink("/usr/bin", os.path.join(w.base, "linked"))
        inside = os.pathsep.join([w.bin, w.tools_dir()])
        unsafe = [
            {"HOME": None}, {"HOME": "/elsewhere"}, {"HOME": w.base + "/../elsewhere"},
            {"WORKLOG_HOME": "/elsewhere"}, {"XDG_CONFIG_HOME": "/elsewhere"}, {"XDG_CONFIG_HOME": "../../.."},
            {"XDG_DATA_HOME": "/elsewhere"}, {"XDG_RUNTIME_DIR": "/run"},
            {"PATH": None}, {"PATH": inside + ":/usr/bin"}, {"PATH": "/usr/bin:" + inside}, {"PATH": inside + ":"},
            {"PATH": os.path.join(w.base, "linked") + ":" + inside},
        ]
        for command in GUARDED_COMMANDS:
            for env in unsafe:
                with self.subTest(command=command, env=env):
                    with self.assertRaisesRegex(RuntimeError, "outside the test's world"):
                        w.invoke(plugin_launch(), Step(command, env=env))

    def test_a_command_that_can_move_the_link_is_refused_with_a_home_outside_the_world(self):
        w = self.world()
        for command in LINKING_COMMANDS:
            for home in (None, "/elsewhere", w.base + "/../elsewhere"):
                with self.subTest(command=command, home=home):
                    with self.assertRaisesRegex(RuntimeError, "outside the test's world"):
                        w.invoke(plugin_launch(), Step(command, env={"HOME": home}))

    def test_the_default_environment_finds_only_fake_schedulers(self):
        w = self.world()
        for command in GUARDED_COMMANDS:
            with self.subTest(command=command, fakes="absent"):
                path = w.environment(Step(command), plugin_launch())["PATH"]
                self.assertEqual([shutil.which(name, path=path) for name in SCHEDULER_PROGRAMS], [None] * 3)
        Machine(w)
        for name in SCHEDULER_PROGRAMS:
            self.assertEqual(shutil.which(name, path=path), os.path.join(w.bin, name))


class FakeSchedulers(AcceptanceCase):

    def test_the_fakes_log_every_call_in_order_and_behave_like_the_real_programs(self):
        w = self.world()
        m = Machine(w)
        m.set_link("/gone/scripts/worklog")

        def call(*argv, stdin=b""):
            return subprocess.run([os.path.join(w.bin, argv[0]), *argv[1:]], input=stdin, env={"LC_ALL": "C"},
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        self.assertEqual(call("launchctl", "bootout", "gui/1/x").returncode, 3)
        self.assertEqual(call("launchctl", "bootstrap", "gui/1", "a b.plist").returncode, 0)
        self.assertEqual(call("launchctl", "bootstrap", "gui/1", "a b.plist").returncode, 5)
        self.assertEqual(call("launchctl", "print", "gui/1/x").returncode, 0)
        self.assertEqual(call("launchctl", "bootout", "gui/1/x").returncode, 0)
        self.assertEqual(call("launchctl", "print", "gui/1/x").returncode, 113)
        self.assertEqual(call("systemctl", "--user", "disable", "--now", "t").returncode, 1)
        self.assertEqual(call("systemctl", "--user", "is-active", "t").returncode, 3)
        self.assertEqual(call("systemctl", "--user", "enable", "--now", "t").returncode, 0)
        self.assertEqual(call("systemctl", "--user", "is-active", "t").returncode, 0)
        empty = call("crontab", "-l")
        self.assertEqual((empty.returncode, empty.stdout), (1, b""))
        self.assertIn(b"no crontab for", empty.stderr)
        self.assertEqual(call("crontab", "-", stdin=b"\xff no newline").returncode, 0)
        self.assertEqual(call("crontab", "-l").stdout, b"\xff no newline")
        m.fail("crontab", "-")
        self.assertEqual(call("crontab", "-", stdin=b"lost").returncode, 1)
        self.assertEqual(call("crontab", "-l").stdout, b"\xff no newline", "a failed write changes nothing")

        calls = [Call(path) for path in m.call_files()]
        self.assertEqual(len(calls), 15, "in the order of their numbers")
        self.assertEqual(calls[1].argv, ["launchctl", "bootstrap", "gui/1", "a b.plist"])
        self.assertEqual([entry.argv[0] for entry in calls], ["launchctl"] * 6 + ["systemctl"] * 4 + ["crontab"] * 5)
        self.assertEqual((calls[0].sees, calls[0].lc_all), ([m.link], "C"), "a dangling link counts as present")


class Readers(unittest.TestCase):

    def test_a_unit_file_is_read_as_systemd_reads_it(self):
        settings = unit_settings('# comment\n[Service]\nExecStart="/h a%%h\\"q\'$HOME\\\\n/worklog" weekly a$$b\n'
                                 'Environment="A=1 $HOME \\\\ %%" B=2\nEnvironment=\'C=x "y"\'\n')
        self.assertEqual(unit_command(settings), ["/h a%h\"q'$HOME\\n/worklog", "weekly", "a$b"])
        self.assertEqual(unit_environment(settings), {"A": "1 $HOME \\ %", "B": "2", "C": 'x "y"'})
        self.assertEqual(calendar_slot("Fri *-*-* 17:05:00"), (5, 17, 5))
        self.assertEqual(calendar_slot("Mon 09:00"), (1, 9, 0))
        for wrong in ('Environment="A=%h"', 'Environment="A=1', 'Environment="A=\\$x"'):
            with self.subTest(setting=wrong), self.assertRaises(AssertionError):
                unit_environment(unit_settings("[Service]\n" + wrong))
        with self.assertRaises(AssertionError):
            unit_command(unit_settings("[Service]\nExecStart=/bin/x a$HOME"))

    def test_a_crontab_is_read_as_cron_and_the_shell_read_it(self):
        line = CronLine("5 17 * * 5 " r"""env 'PATH=/a b:/c' 'WORKLOG_HOME=/d 5'\%\%\''$x' '/h/worklog' weekly """
                        ">> '/l 1' 2>&1")
        self.assertEqual((line.time, line.command), ("5 17 * * 5", ["/h/worklog", "weekly"]))
        self.assertEqual(line.environment, {"PATH": "/a b:/c", "WORKLOG_HOME": "/d 5%%'$x"})
        self.assertEqual(line.redirect, ">>/l 12>&1")
        self.assertEqual(CronLine("@reboot env A=1 job").time, "@reboot")
        self.assertEqual(line.shell_commands["leaves the backslash"].count("\\%"), 2)
        self.assertNotIn("\\%", line.shell_commands["removes the backslash"])
        for wrong, reason in ((r"'A=5%'", "cut"), (r"'A=5\\%'", "cut"), (r"'A=5\%'", "depends")):
            with self.subTest(line=wrong), self.assertRaisesRegex(AssertionError, reason):
                CronLine(f"@reboot env {wrong} job")

        block = BEGIN + b"\nx\n" + END + b"\n"
        self.assertEqual(split_table(b"a\n" + block + b"b"), (b"a\nb", b"x\n"))
        for wrong in (b"a", block + block, b"a" + block, BEGIN + b"\nx\n"):
            with self.subTest(table=wrong), self.assertRaises(AssertionError):
                split_table(wrong)


if __name__ == "__main__":
    unittest.main()
