"""The scheduled job as each scheduler would run it: quoting, the order of PATH, and the variables it gets."""

import json
import os
import pwd
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import scheduling_kit as sched  # noqa: E402

SPECIAL = "da ta%h\"q'b\\n$HOME&<x>"  # a backslash before an n, a systemd specifier and a variable among them


class JobCase(sched.SchedulingCase):
    def installed(self, world, scheduler, *options, **changes):
        self.assert_ok(world.add_scheduler(scheduler).run("install", "--scheduler", scheduler, *options, **changes))
        return world.job(scheduler)

    def job_path(self, world, **changes):
        return self.installed(world, "cron", **changes)[1]["PATH"].split(os.pathsep)


NON_ASCII = "h\u00e9m\u00e9 \u65e5\u672c"


class DecoderTest(sched.SchedulingCase):
    """The readers of the definitions, on samples written by hand from the manual pages."""

    def test_unit_file_words_follow_the_quoting_rules_of_systemd(self):
        samples = {
            r'''"A=b c" D=e''': ["A=b c", "D=e"], r'''"A=q\"r\\s't"''': ["A=q\"r\\s't"], r"A=\x24\x20b": ["A=$ b"],
            "'a $b' \\s": ["a $b", " "],
        }
        for text, words in samples.items():
            with self.subTest(text):
                self.assertEqual(sched.systemd_words(text), words)
        self.assertEqual(sched.without_specifiers("a%%h%%"), "a%h%")

    def test_what_a_scheduler_would_misread_is_an_error(self):
        misread = {"an unknown escape": lambda: sched.systemd_words(r"a\$b"),
                   "an open quote": lambda: sched.systemd_words("'a"),
                   "a specifier": lambda: sched.without_specifiers("a%h"),
                   "a specifier after a percent sign": lambda: sched.without_specifiers("a%%%h")}
        for name, read in misread.items():
            with self.subTest(name), self.assertRaises(AssertionError):
                read()

    def test_a_correct_unit_and_crontab_are_read_back_as_the_command_and_its_variables(self):
        world = self.world(data="da%ta")
        sched.write_bytes(world.service, b"[Service]\nType=oneshot\nEnvironment=\"PATH=/a b:/c\"\n"
                                         b"Environment=WORKLOG_HOME=/d%%h$x\nExecStart=\"/h o/worklog\" weekly\n")
        self.assertEqual(world.job("systemd"),
                         (["/h o/worklog", "weekly"], {"PATH": "/a b:/c", "WORKLOG_HOME": "/d%h$x"}))

        command = " env 'PATH=/a b' 'WORKLOG_HOME=/d'\\%%'h' /h/worklog weekly >> %s 2>&1\n" % (
            os.path.join(world.data, "logs", "cron.log").replace("%", "\\%"))
        lines = [schedule + command for schedule in ("5 17 * * 5", "0 10 * * 6", "0 9 * * 1", "0 9 * * 2", "@reboot")]
        sched.write_bytes(world.table, sched.BEGIN + b"\n" + "".join(lines).encode() + sched.END + b"\n")
        self.assertEqual(world.job("cron"), (["/h/worklog", "weekly"], {"PATH": "/a b", "WORKLOG_HOME": "/d%h"}))


    def test_a_cron_command_that_needs_one_kind_of_cron_is_an_error(self):
        samples = {"an escape inside quotes": r"env 'A=\%'", "no escape": "env 'A=%'",
                   "an escaped backslash before it": r"env 'A=\\%'"}
        for name, command in samples.items():
            with self.subTest(name), self.assertRaises(AssertionError):
                sched.cron_words(command)
        self.assertEqual(sched.cron_words("env A=% b"), ["env", "A="], "the first bare % ends the command")
        self.assertEqual(sched.cron_words(r"env 'A='\%\%'b'\''c'\%"), ["env", "A=%%b'c%"])


class QuotingTest(JobCase):
    def assert_job_is_unchanged(self, scheduler, home, data=SPECIAL):
        world = self.world(home=home, data=data, model_dir="model " + data)

        command, environment = self.installed(world, scheduler)

        self.assertEqual(command, [world.link, "weekly"])
        self.assertEqual(environment["WORKLOG_HOME"], world.data)
        self.assertEqual(environment["PATH"].split(os.pathsep),
                         [world.python_dir, world.model_dir] + sched.SYSTEM_PATH)
        return world, environment

    def test_special_characters_reach_a_launchd_job_unchanged(self):
        world, environment = self.assert_job_is_unchanged("launchd", "home=" + SPECIAL)

        self.assertEqual(environment["HOME"], world.home)

    def test_special_characters_reach_a_systemd_job_unchanged(self):
        # The home is part of the program path, where `$` stays single. systemd refuses quotes and backslashes there.
        self.assert_job_is_unchanged("systemd", "ho me%h$x=y")

    def test_letters_beyond_ascii_reach_the_job_of_every_scheduler_unchanged(self):
        for scheduler in sched.SCHEDULERS:
            with self.subTest(scheduler):
                self.assert_job_is_unchanged(scheduler, NON_ASCII, "data " + NON_ASCII)

    def test_a_quote_or_a_backslash_in_the_link_path_is_refused_for_systemd(self):
        def install_in(world, home):
            world.add_scheduler("systemd")
            os.mkdir(world.path(home))
            world.before = world.snapshot()
            return world.run("install", "--scheduler", "systemd", HOME=world.path(home))

        for name, world, home, done in self.table({name: name for name in ('a"b', "a'b", "a\\b")}, install_in):
            with self.subTest(name):
                self.assert_refused(world, done, world.before, world.path(home, ".local", "bin", "worklog"))

    def test_special_characters_reach_a_cron_job_unchanged(self):
        special = SPECIAL.replace("\\", "")  # refused with cron, see CronRefusalTest

        self.assert_job_is_unchanged("cron", "home " + special, special)

    def test_percent_signs_at_the_ends_doubled_and_beside_a_quote_reach_a_cron_job_unchanged(self):
        self.assert_job_is_unchanged("cron", "%a%%b'%'c%", "%=a%%b'%'c%")


class CronRefusalTest(JobCase):
    """What the other schedulers accept and a crontab line cannot carry."""

    def test_a_backslash_in_any_value_and_an_equals_sign_in_the_link_path_are_refused_with_the_value(self):
        cases = {"backslash in the home": ("home", "a\\b"), "backslash in the data directory": ("data", "a\\b"),
                 "backslash in a PATH directory": ("model", "a\\b"), "equals sign in the home": ("home", "a=b")}

        def install_with(world, case):
            place, name = case
            world.add_scheduler("cron")
            directory = world.path(name)
            os.mkdir(directory)
            model = sched.write_bytes(os.path.join(directory, "claude"), sched.NODE_SCRIPT.encode(), 0o755)
            changes = {"home": {"HOME": directory}, "data": {"WORKLOG_HOME": directory},
                       "model": {"WORKLOG_CLAUDE_BIN": model}}[place]
            world.before = world.snapshot()
            return world.run("install", "--scheduler", "cron", **changes)

        for name, world, (place, directory), done in self.table(cases, install_with):
            with self.subTest(name):
                value = world.path(directory)
                value = os.path.join(value, ".local", "bin", "worklog") if place == "home" else value
                self.assert_refused(world, done, world.before, value)


class JobPathTest(JobCase):
    def test_a_directory_that_comes_up_twice_is_kept_at_its_first_place(self):
        world = self.world()
        shared = os.path.join(world.python_dir, "claude")
        os.rename(world.model, shared)
        with self.subTest("the binary beside python3"):
            self.assertEqual(self.job_path(world), [world.python_dir] + sched.SYSTEM_PATH)

        world = self.world()
        with self.subTest("the binary in a system directory"):  # an executable file; it is never started
            self.assertEqual(self.job_path(world, WORKLOG_CLAUDE_BIN="/usr/bin/env"),
                             [world.python_dir, "/usr/bin", "/bin", "/usr/sbin", "/sbin"])

    def test_the_directory_of_a_symlinked_python3_is_the_one_it_was_found_in(self):
        world = self.world()
        found = os.path.join(world.python_dir, "python3")
        real = world.path("versions", "python3.demo")
        os.mkdir(os.path.dirname(real))
        os.rename(found, real)
        os.symlink(real, found)

        self.assertEqual(self.job_path(world)[0], world.python_dir)

    def test_without_python3_on_path_the_directory_of_the_running_interpreter_comes_first(self):
        world = self.world()
        os.remove(os.path.join(world.python_dir, "python3"))
        first = os.path.dirname(sys.executable)

        wanted = [first, world.model_dir] + [path for path in sched.SYSTEM_PATH if path != first]
        self.assertEqual(self.job_path(world), wanted)


class JobEnvironmentTest(JobCase):
    WANTED = {
        "launchd": {"PATH", "HOME", "USER", "LOGNAME", "WORKLOG_HOME"}, "systemd": {"PATH", "WORKLOG_HOME"},
        "cron": {"PATH", "WORKLOG_HOME"},
    }

    def test_the_job_gets_only_the_listed_variables_although_the_binary_and_claude_home_are_set(self):
        for scheduler, wanted in self.WANTED.items():
            with self.subTest(scheduler):
                world = self.world()
                claude_home = world.path("chosen-claude-home")
                sched.write_bytes(os.path.join(claude_home, "skills", "weekly-report", "SKILL.md"), b"# Rules\n")

                _command, environment = self.installed(
                    world, scheduler, CLAUDE_HOME=claude_home, WORKLOG_CLAUDE_BIN=world.model)

                self.assertEqual(set(environment), wanted)
                login = pwd.getpwuid(os.getuid()).pw_name  # the caller's USER and LOGNAME say "demo"
                for variable in wanted & {"USER", "LOGNAME"}:
                    self.assertEqual(environment[variable], login)
                self.assertEqual(world.holders(b"chosen-claude-home"), [], "CLAUDE_HOME was written")

    def test_the_data_directory_in_the_job_is_the_resolved_one(self):
        def install_with(world, case):
            changes, _wanted = case
            world.add_scheduler("cron")
            changes = {key: value and value.replace("ROOT", world.root) for key, value in changes.items()}
            return world.run("install", "--scheduler", "cron", **changes)

        cases = {
            "relative": ({"WORKLOG_HOME": "some/data"}, "some/data"),
            "home shorthand": ({"WORKLOG_HOME": "~/data"}, "home/data"),
            "XDG_DATA_HOME": ({"WORKLOG_HOME": None, "XDG_DATA_HOME": "ROOT/xdg"}, "xdg/worklog"),
            "default": ({"WORKLOG_HOME": ""}, "home/.local/share/worklog"),
        }
        for name, world, (_changes, wanted), done in self.table(cases, install_with):
            with self.subTest(name):
                self.assert_ok(done)
                world.data = world.path(wanted)  # cron_job checks the log path against it
                self.assertEqual(world.job("cron")[1]["WORKLOG_HOME"], world.data)
                self.assertTrue(os.path.isfile(os.path.join(world.data, "config.json")))

    def test_a_relative_xdg_config_home_is_ignored(self):
        world = self.world()

        world.add_scheduler("systemd")
        self.assert_ok(world.run("install", "--scheduler", "systemd", XDG_CONFIG_HOME="config"))

        units = os.path.join(world.home, ".config", "systemd", "user")
        self.assertEqual(sorted(os.listdir(units)), ["worklog-weekly.service", "worklog-weekly.timer"])
        self.assertFalse(os.path.exists(world.xdg_config))


class ConfigWriteTest(JobCase):
    def test_install_replaces_only_the_binary_in_the_config_and_makes_it_private(self):
        world = self.world()
        other = {"claude_bin": "/old/claude", "theme": "caf\u00e9", "nested": {"list": [1, None, True]}}
        sched.write_bytes(world.config, json.dumps(other).encode(), 0o644)

        self.installed(world, "cron")

        kind, mode, content = sched.described(world.config)
        self.assertEqual((kind, mode), ("file", 0o600))
        self.assertEqual(json.loads(content), dict(other, claude_bin=world.model))
        self.assertEqual(sorted(os.listdir(world.data)), ["config.json", "logs"])


if __name__ == "__main__":
    unittest.main()
