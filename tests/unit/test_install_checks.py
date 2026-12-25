"""What `install` accepts and refuses: the model binary, its `#!` line, the scheduler, and values it cannot write."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract_kit as kit  # noqa: E402
import scheduling_kit as sched  # noqa: E402

Outcome = sched.Outcome
NO_BUS = {"--user show-environment": Outcome(1, "Failed to connect to bus\n")}

SHELL_LINES = (
    "#!/bin/sh", "#! /bin/sh", "#!/bin/sh -e", "#!/bin/bash", "#!/bin/zsh", "#!/bin/dash", "#!/opt/x/bin/ksh",
    "#!/bin/mksh", "#!/bin/ash", "#!/usr/bin/env bash", "#!/bin/env sh", "#!/usr/bin/env /opt/x/bin/bash",
    "#!/usr/bin/env -i bash", "#!/usr/bin/env FOO=1 bash", "#!/usr/bin/env -S bash", "#!/usr/bin/env -Sbash -e",
    "#!/usr/bin/env -S bash -e", "#!/usr/bin/env -vS bash -e", "#!/usr/bin/env --split-string=bash -e",
    "#!/usr/bin/env -S -i FOO=1 BAR=2 bash -e", "#!/usr/bin/env -S FOO='a b' bash", "#!/usr/bin/env -S -u FOO bash",
    "#!/usr/bin/env -S --unset=FOO bash", "#!/usr/bin/env -S -C /tmp bash", "#!/usr/bin/env -S -P /opt/x/bin bash",
)
OTHER_LINES = (
    "#!/usr/bin/env node", "#!/usr/bin/env -S node --flag", "#!/usr/bin/env -S FOO=bash node",
    "#!/usr/bin/env -S -u bash node", "#!/usr/bin/env -S node /bin/sh", "#!/opt/bash/bin/node", "#!/usr/bin/python3",
    "#!/usr/bin/fish", "#!/usr/bin/env -S -C /opt/bash node", "#!/usr/bin/env -S -P /opt/bash node",
)
OTHER_CONTENTS = {
    "an empty file": b"", "no interpreter line": b"echo /bin/sh\n", "an empty interpreter line": b"#!\n",
    "env without a program": b"#!/usr/bin/env\n", "a shell on the second line": b"\n#!/bin/sh\n",
    "a binary file": b"\x7fELF\x02\x01\x01\x00\xff\xfe#!/bin/sh\n" + bytes(range(256)) * 64,
    "an interpreter that is not UTF-8": b"#!/opt/caf\xe9/node\n",
}


class InstallCase(sched.SchedulingCase):
    def install(self, world, *options, **changes):
        """Install with cron, the scheduler with the fewest calls, unless the options name another."""
        if "--scheduler" not in options:
            world.add_scheduler("cron")
            options = ("--scheduler", "cron") + options
        return world.run("install", *options, **changes)

    def saved_binary(self, world):
        self.assertTrue(os.path.isfile(world.config), "no config.json")
        return json.loads(sched.read_bytes(world.config))["claude_bin"]


class FenceTest(sched.SchedulingCase):
    """The fence these tests rely on, tried with harmless programs and files."""

    def test_it_stops_a_program_or_a_write_outside_the_world(self):
        outside = tempfile.mkdtemp(prefix="worklog-p2-outside-")
        self.addCleanup(os.rmdir, outside)
        cases = {
            "a program by absolute path": "import subprocess; subprocess.run(['/usr/bin/true'])",
            "a program found without PATH": "import subprocess; subprocess.run(['true'], env={})",
            "a shell": "import subprocess; subprocess.run('true', shell=True)",
            "a new file": "open(%r, 'w')" % os.path.join(outside, "x"),
            "a new link": "import os; os.symlink('/x', %r)" % os.path.join(outside, "x"),
        }
        for name, code in cases.items():
            with self.subTest(name):
                world = sched.World()
                self.addCleanup(world.destroy)
                entry = sched.write_bytes(world.path("entry.py"), code.encode())
                self.assertEqual(world.run(entry=entry).status, 99)
                self.assertNotEqual(world.violation(), "")

    def test_it_lets_a_fake_program_and_a_write_inside_the_world_through_and_sets_the_platform(self):
        world = self.world().add_scheduler("systemd")
        code = ("import platform, subprocess, sys\nsubprocess.run(['systemctl', '--user', 'a b'], check=True)\n"
                "open('made', 'w').close()\nprint(sys.platform, platform.system())\n")
        done = world.run(entry=sched.write_bytes(world.path("entry.py"), code.encode()), platform="darwin")

        self.assertEqual(done, (0, "darwin Darwin\n", ""))
        self.assertEqual(world.calls("systemd"), [["--user", "a b"]])
        self.assertTrue(os.path.exists(world.path("made")))


class InterpreterLineTest(InstallCase):
    """The `#!` check, which applies to a binary found on PATH only."""

    def install_content(self, world, content):
        sched.write_bytes(world.model, content, 0o755)
        world.add_scheduler("cron")
        world.before = world.snapshot()
        return self.install(world, CLAUDE_HOME=None)

    def test_a_shell_script_found_on_path_is_refused_with_its_path_and_the_option(self):
        cases = {line: line.encode() + b"\nexec something\n" for line in SHELL_LINES}
        cases["no final newline"] = b"#!/bin/sh"
        for name, world, _content, done in self.table(cases, self.install_content):
            with self.subTest(name):
                self.assert_refused(world, done, world.before, world.model, "--claude-bin")

    def test_any_other_interpreter_or_content_found_on_path_is_accepted(self):
        cases = {line: line.encode() + b"\n// demo\n" for line in OTHER_LINES}
        cases.update(OTHER_CONTENTS)
        for name, world, _content, done in self.table(cases, self.install_content):
            with self.subTest(name):
                self.assert_ok(done)
                self.assertEqual(self.saved_binary(world), world.model)

    @sched.needs_permissions
    def test_a_binary_found_on_path_that_can_run_but_not_be_read_is_accepted(self):
        world = self.world()
        os.chmod(world.model, 0o111)

        self.assert_ok(self.install(world))

        self.assertEqual(self.saved_binary(world), world.model)

    def test_a_shell_script_named_by_the_option_or_the_variable_is_accepted(self):
        def install_named(world, how):
            script = sched.write_bytes(world.path("wrapper"), b"#!/bin/sh\nexec something\n", 0o755)
            if how == "option":
                return self.install(world, "--claude-bin", script)
            return self.install(world, WORKLOG_CLAUDE_BIN=script)

        for name, world, _how, done in self.table({"option": "option", "variable": "variable"}, install_named):
            with self.subTest(name):
                self.assert_ok(done)
                self.assertEqual(self.saved_binary(world), world.path("wrapper"))


class BinarySearchTest(InstallCase):
    SOURCES = ("--claude-bin", "WORKLOG_CLAUDE_BIN", "PATH")

    def test_the_option_wins_over_the_variable_and_the_variable_over_path_and_the_source_is_reported(self):
        def install_from(world, source):
            named = {name: sched.write_bytes(world.path(name, "claude"), b"#!/usr/bin/env node\n", 0o755)
                     for name in ("option", "variable")}
            options = ("--claude-bin", named["option"]) if source == "--claude-bin" else ()
            variable = {"PATH": "", "WORKLOG_CLAUDE_BIN": named["variable"]}.get(source, named["variable"])
            return self.install(world, *options, WORKLOG_CLAUDE_BIN=variable)

        places = {"--claude-bin": "option", "WORKLOG_CLAUDE_BIN": "variable", "PATH": "model"}
        for name, world, source, done in self.table({name: name for name in self.SOURCES}, install_from):
            with self.subTest(name):
                self.assert_ok(done)
                wanted = world.path(places[source], "claude")
                self.assertEqual(self.saved_binary(world), wanted)
                lines = [line for line in done.out.splitlines() if wanted in line]
                self.assertEqual(len(lines), 1, done.out)
                without_paths = lines[0].replace(wanted, "")
                self.assertEqual([word for word in self.SOURCES if word in without_paths], [source])

    def test_an_explicit_binary_that_cannot_run_is_refused_although_path_has_a_good_one(self):
        def install_bad(world, case):
            how, kind = case
            path = world.path("bad")
            if kind == "directory":
                os.mkdir(path)
            elif kind == "not executable":
                sched.write_bytes(path, b"x")
            world.add_scheduler("cron")
            world.before = world.snapshot()
            if how == "option":
                return self.install(world, "--claude-bin", path)
            return self.install(world, WORKLOG_CLAUDE_BIN=path)

        cases = {"%s, %s" % (how, kind): (how, kind) for how in ("option", "variable")
                 for kind in ("missing", "directory", "not executable")}
        for name, world, _case, done in self.table(cases, install_bad):
            with self.subTest(name):
                self.assert_refused(world, done, world.before, world.path("bad"))

    def test_the_first_executable_claude_on_path_decides_and_is_not_passed_over_for_a_later_one(self):
        world = self.world().add_scheduler("cron")
        not_executable = os.path.dirname(sched.write_bytes(world.path("one", "claude"), b"x"))
        shell_script = sched.write_bytes(world.path("two", "claude"), b"#!/bin/sh\n", 0o755)
        path = os.pathsep.join([not_executable, os.path.dirname(shell_script), world.env["PATH"]])
        before = world.snapshot()

        done = self.install(world, PATH=path)

        self.assert_refused(world, done, before, shell_script, "--claude-bin")

    def test_no_claude_anywhere_is_refused(self):
        world = self.world().add_scheduler("cron")
        os.remove(world.model)
        before = world.snapshot()

        self.assert_refused(world, self.install(world), before, "claude")

    def test_the_binary_is_saved_as_an_absolute_path_with_its_symlinks_kept(self):
        def install_relative(world, how):
            sched.write_bytes(world.path("versions", "1.2.3"), b"#!/usr/bin/env node\n", 0o755)
            os.mkdir(world.path("links"))
            os.symlink("../versions/1.2.3", world.path("links", "claude"))
            relative = os.path.join("links", "claude")  # the program runs in the world's root
            if how == "option":
                return self.install(world, "--claude-bin", relative)
            if how == "variable":
                return self.install(world, WORKLOG_CLAUDE_BIN=relative)
            return self.install(world, PATH=os.pathsep.join(["links", world.python_dir, world.tools]))

        cases = {how: how for how in ("option", "variable", "path")}
        for name, world, _how, done in self.table(cases, install_relative):
            with self.subTest(name):
                self.assert_ok(done)
                self.assertEqual(self.saved_binary(world), world.path("links", "claude"))
                self.assertIn(world.path("links"), world.job("cron")[1]["PATH"].split(os.pathsep))


class SchedulerChoiceTest(InstallCase):
    def test_auto_takes_launchd_on_darwin_and_elsewhere_systemd_before_cron(self):
        everything = dict.fromkeys(sched.SCHEDULERS)
        cases = {
            "darwin with everything": ("darwin", everything, "launchd"),
            "linux with everything": ("linux", everything, "systemd"),
            "linux without a user systemd": ("linux", dict(everything, systemd=NO_BUS), "cron"),
            "linux without systemctl": ("linux", {"launchd": None, "cron": None}, "cron"),
            "linux without crontab": ("linux", {"systemd": None}, "systemd"),
        }

        def install_auto(world, case):
            platform, programs, _wanted = case
            for scheduler, outcomes in programs.items():
                world.add_scheduler(scheduler, outcomes)
            return world.run("install", platform=platform)

        for name, world, (_platform, _programs, wanted), done in self.table(cases, install_auto):
            with self.subTest(name):
                self.assert_ok(done)
                self.assertEqual(world.definitions(), [wanted])
                self.assertEqual({call[0] for call in world.changing_calls()}, {sched.PROGRAMS[wanted]})

    def test_auto_is_refused_when_no_scheduler_is_usable(self):
        cases = {
            "nothing on path": {}, "a user systemd that does not answer": {"systemd": NO_BUS},
            "launchctl on linux": {"launchd": None},
        }

        def install_auto(world, programs):
            for scheduler, outcomes in programs.items():
                world.add_scheduler(scheduler, outcomes)
            world.before = world.snapshot()
            return world.run("install", "--scheduler", "auto")

        for name, world, _programs, done in self.table(cases, install_auto):
            with self.subTest(name):
                self.assert_refused(world, done, world.before)
                self.assertRegex(done.err, "(?i)scheduler|systemctl|crontab")

    def test_an_explicit_scheduler_whose_program_is_missing_is_refused_although_the_others_are_there(self):
        def install_missing(world, scheduler):
            for other in set(sched.SCHEDULERS) - {scheduler}:
                world.add_scheduler(other)
            world.before = world.snapshot()
            return world.run("install", "--scheduler", scheduler)

        for name, world, scheduler, done in self.table({name: name for name in sched.SCHEDULERS}, install_missing):
            with self.subTest(name):
                self.assert_refused(world, done, world.before, sched.PROGRAMS[scheduler])

    def test_a_failing_call_is_reported_and_leaves_what_was_written_unless_it_is_the_bootout(self):
        uid = os.getuid()
        cases = {
            "bootout": ("launchd", "bootout gui/%d/%s" % (uid, sched.LABEL), 0),
            "bootstrap": ("launchd", "bootstrap", 1),
            "daemon-reload": ("systemd", "--user daemon-reload", 1),
            "enable": ("systemd", "--user enable --now worklog-weekly.timer", 1),
            "crontab write": ("cron", "-", 1),
        }

        def install_failing(world, case):
            scheduler, line, _status = case
            if line == "bootstrap":
                line = "bootstrap gui/%d %s" % (uid, world.plist)
            world.add_scheduler(scheduler, {line: Outcome(5, "demo failure\n")})
            return world.run("install", "--scheduler", scheduler)

        for name, world, (scheduler, _line, status), done in self.table(cases, install_failing):
            with self.subTest(name):
                self.assertEqual(done.status, status, done.err[-400:])
                self.assertTrue(world.changing_calls(), "the scheduler was not called")
                self.assertEqual(self.saved_binary(world), world.model)
                self.assertTrue(os.path.islink(world.link))
                if scheduler != "cron":
                    self.assertEqual(world.definitions(), [scheduler])
                if status:
                    self.assert_reported(done, sched.PROGRAMS[scheduler])


class UnwritableValueTest(InstallCase):
    def test_a_newline_in_a_value_of_the_job_is_refused_for_every_scheduler(self):
        cases = {"data directory, " + name: (name, "data") for name in sched.SCHEDULERS}
        cases.update({"home, cron": ("cron", "home"), "model directory, systemd": ("systemd", "model")})

        def install_newline(world, case):
            scheduler, place = case
            world.add_scheduler(scheduler)
            broken = world.path("a\nb")
            os.mkdir(broken)
            model = sched.write_bytes(os.path.join(broken, "claude"), b"#!/usr/bin/env node\n", 0o755)
            changes = {"data": {"WORKLOG_HOME": broken}, "home": {"HOME": broken},
                       "model": {"WORKLOG_CLAUDE_BIN": model}}[place]
            world.before = world.snapshot()
            return world.run("install", "--scheduler", scheduler, **changes)

        for name, world, _case, done in self.table(cases, install_newline):
            with self.subTest(name):
                self.assert_refused(world, done, world.before)
                self.assertRegex(done.err, "(?i)newline")

    def test_a_control_character_or_bytes_that_are_not_utf_8_are_refused_in_a_line_that_prints_safely(self):
        not_utf8 = os.fsdecode(b"a\xffb")
        cases = {
            "tab, cron": ("cron", "WORKLOG_HOME", "a\tb"),
            "carriage return, systemd": ("systemd", "WORKLOG_HOME", "a\rb"),
            "code point 1, launchd": ("launchd", "WORKLOG_HOME", "a\x01b"),
            "code point 127, systemd": ("systemd", "WORKLOG_HOME", "a\x7fb"),
            "tab in the path of the units": ("systemd", "XDG_CONFIG_HOME", "a\tb"),
        }
        cases.update({"not UTF-8, " + name: (name, "WORKLOG_HOME", not_utf8) for name in sched.SCHEDULERS})

        def install_with(world, case):
            scheduler, variable, name = case
            world.add_scheduler(scheduler)
            world.before = world.snapshot()
            return world.run("install", "--scheduler", scheduler, **{variable: world.path(name)})

        for name, world, _case, done in self.table(cases, install_with):
            with self.subTest(name):
                self.assert_refused(world, done, world.before)

    def test_a_colon_in_the_directory_of_python3_or_of_the_binary_is_refused(self):
        def install_colon(world, place):
            world.add_scheduler("cron")
            program = world.path("a:b", "claude" if place == "binary" else "python3")
            os.mkdir(os.path.dirname(program))
            if place == "binary":
                sched.write_bytes(program, b"#!/usr/bin/env node\n", 0o755)
                options = {"WORKLOG_CLAUDE_BIN": program}
            else:  # PATH cannot name such a directory, so the running interpreter is the one that has it
                os.remove(os.path.join(world.python_dir, "python3"))
                os.symlink(sys.executable, program)
                options = {"python": program}
            world.before = world.snapshot()
            return world.run("install", "--scheduler", "cron", **options)

        for name, world, _place, done in self.table({"python3": "python3", "binary": "binary"}, install_colon):
            with self.subTest(name):
                self.assert_refused(world, done, world.before)
                self.assertRegex(done.err, "(?i)colon|a:b")


class EntryPointTest(InstallCase):
    def test_an_entry_point_whose_real_path_is_not_scripts_worklog_is_refused_whatever_name_started_it(self):
        def install_from(world, case):
            place, is_linked = case
            entry = world.copy_plugin(place)
            if is_linked:
                os.makedirs(world.path("linked", "scripts"))
                os.symlink(entry, world.path("linked", sched.ENTRY))
            world.entry = entry
            world.add_scheduler("cron")
            world.before = world.snapshot()
            return self.install(world, entry=world.path("linked", sched.ENTRY) if is_linked else entry)

        sbin = os.path.join("sbin", "worklog")
        cases = {"another directory": (sbin, False), "another name": (os.path.join("scripts", "worklog-dev"), False),
                 "a link named scripts/worklog": (sbin, True)}
        for name, world, _case, done in self.table(cases, install_from):
            with self.subTest(name):
                self.assert_refused(world, done, world.before, world.entry)

    def test_a_link_with_another_name_to_a_scripts_worklog_is_accepted(self):
        world = self.world()
        started = world.path("started")
        entry = world.copy_plugin()
        os.symlink(entry, started)

        self.assert_ok(self.install(world, entry=started))

        self.assertEqual(os.readlink(world.link), entry)

    def test_a_link_to_another_entry_point_is_replaced(self):
        world = self.world()
        entry = world.copy_plugin()
        world.set_link(world.path("cache", "gone", sched.ENTRY))

        self.assert_ok(self.install(world, entry=entry))

        self.assertEqual(os.readlink(world.link), entry)

    def test_anything_else_in_place_of_the_link_is_refused(self):
        def install_beside(world, kind):
            entry = world.copy_plugin()
            world.add_scheduler("cron")
            if kind == "a file":
                sched.write_bytes(world.link, b"mine", 0o755)
            elif kind == "a directory":
                os.makedirs(world.link)
            else:
                world.set_link(kind)
            world.before = world.snapshot()
            return self.install(world, entry=entry)

        kinds = ("a file", "a directory", "/x/worklog", "/x/sbin/worklog", "/x/scripts/worklog-old")
        for name, world, _kind, done in self.table({kind: kind for kind in kinds}, install_beside):
            with self.subTest(name):
                self.assert_refused(world, done, world.before, world.link)


class SafeOutputTest(InstallCase):
    """The name of the model binary is not part of the job, so a control character in it matters only in print."""

    NAMES = {"escape": "cla\x1b[31mude", "newline": "cla\nude"}

    def test_a_binary_with_a_control_character_in_its_name_is_accepted_and_printed_safely(self):
        def install_named(world, name):
            program = sched.write_bytes(world.path("named", name), sched.NODE_SCRIPT.encode(), 0o755)
            return self.install(world, WORKLOG_CLAUDE_BIN=program)

        for name, world, binary, done in self.table(self.NAMES, install_named):
            with self.subTest(name):
                self.assert_ok(done)
                self.assertEqual(self.saved_binary(world), world.path("named", binary))
                lines = (done.out + done.err).split("\n")
                self.assertEqual([line for line in lines if not line.isprintable()], [])
                about_binary = [line for line in lines if world.path("named") in line and "ude" in line]
                self.assertEqual(len(about_binary), 1, lines)

    def test_the_refusal_of_a_missing_binary_with_a_control_character_in_its_name_prints_safely(self):
        def install_missing(world, name):
            world.add_scheduler("cron")
            world.before = world.snapshot()
            return self.install(world, WORKLOG_CLAUDE_BIN=world.path(name))

        for name, world, _binary, done in self.table(self.NAMES, install_missing):
            with self.subTest(name):
                self.assert_refused(world, done, world.before, "WORKLOG_CLAUDE_BIN")


class FailingWriteTest(InstallCase):
    """A directory that `install` cannot make or write is reported; what was written before stays."""

    def assert_write_failure(self, world, done, path):
        self.assertNotIn("Traceback", done.err)
        self.assertEqual(done.status, 1, done.err[-400:])
        self.assertRegex(done.err, r"\Aworklog: [^\n]+\n\Z")
        self.assertIn(path, done.err)
        self.assertEqual(world.changing_calls(), [])
        self.assertEqual(self.saved_binary(world), world.model)

    def places(self, world):
        return {
            "the directory of the link": ("cron", os.path.dirname(world.link)),
            "the directory of the plist": ("launchd", os.path.dirname(world.plist)),
            "the directory of the units": ("systemd", os.path.dirname(world.service)),
        }

    def test_a_file_where_a_directory_must_be_is_reported_with_its_path(self):
        for name in self.places(self.world()):
            with self.subTest(name):
                world = self.world()
                scheduler, directory = self.places(world)[name]
                obstacle = sched.write_bytes(os.path.dirname(directory), b"mine")  # one level up, such as ~/.local
                world.add_scheduler(scheduler)

                self.assert_write_failure(world, world.run("install", "--scheduler", scheduler), obstacle)

                self.assertEqual(sched.read_bytes(obstacle), b"mine")

    @sched.needs_permissions
    def test_a_directory_that_may_not_be_written_is_reported_with_its_path(self):
        for name in self.places(self.world()):
            with self.subTest(name):
                world = self.world()
                scheduler, directory = self.places(world)[name]
                os.makedirs(directory)
                os.chmod(directory, 0o500)
                world.add_scheduler(scheduler)

                self.assert_write_failure(world, world.run("install", "--scheduler", scheduler), directory)


class OtherDataDirectoryTest(InstallCase):
    def test_what_the_default_data_directory_holds_gives_one_warning_only_when_another_one_is_used(self):
        record, report = os.path.join("sessions", "2026", "12", "2026-12-14-demo.json"), "reports/2026-12-11.md"
        cases = {
            "records": ([record], False, 1), "reports": ([report], False, 1), "both": ([record, report], False, 1),
            "neither": ([], False, 0), "records, default in use": ([record], True, 0),
            "reports, default in use": ([report], True, 0),
        }

        def install_beside(world, case):
            held, uses_default, _warnings = case
            default = os.path.join(world.home, ".local", "share", "worklog")
            os.makedirs(os.path.join(default, "sessions", "2026", "12"))
            os.makedirs(os.path.join(default, "reports"))
            for name in held:
                sched.write_bytes(os.path.join(default, name), b"{}")
            return self.install(world, WORKLOG_HOME=None if uses_default else world.data)

        for name, world, (_held, _default, warnings), done in self.table(cases, install_beside):
            with self.subTest(name):
                self.assert_ok(done)
                self.assertEqual(len(done.err.splitlines()), warnings, done.err)
                if warnings:
                    self.assertIn(world.data, done.err)
                    self.assertIn(os.path.join(world.home, ".local", "share", "worklog"), done.err)


if __name__ == "__main__":
    unittest.main()
