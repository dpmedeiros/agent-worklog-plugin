"""When `digest`, `save` and `report` re-point `~/.local/bin/worklog`, and that a failure to do so changes nothing
else. The scheduled job follows another rule: see `test_link_siblings.py`."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract_kit as kit  # noqa: E402
import scheduling_kit as sched  # noqa: E402

NO_FILE = object()
RAW = b"{not json"
CLOSED_AT = "2026-12-22T12:00:00"
REPORT_TEXT = b"- Tidied the loader module\n"
COMMANDS = {"digest": ("digest",), "digest as JSON": ("digest", "--json"), "save": ("save",), "report": ("report",)}
REPOINTED = {  # own version, version of the link's target
    "a number compared as a number": ("0.10.0", "0.9.0"), "a longer lower target": ("1.0", "0.9.9"),
    "a longer own version": ("1.2.1", "1.2"), "the first number decides": ("2.0.0", "1.99.99"),
}
LEFT_ALONE = {
    "equal but for a zero in the own version": ("1.2.0", "1.2"),
    "equal but for a zero in the target version": ("1.2", "1.2.0"), "equal": ("1.2.3", "1.2.3"),
    "a higher target": ("0.9.0", "0.10.0"), "a longer higher target": ("1.2", "1.2.1"),
    "own version not numeric": ("2.0.0-beta", "1.0.0"), "target version not numeric": ("2.0.0", "1.0.0-beta"),
    "own version empty": ("", "1.0.0"), "target version with an empty part": ("2.0.0", "1..0"),
    "a digit int() does not take": ("2.0.0", "1.\u00b2.0"), "own file missing": (NO_FILE, "1.0.0"),
    "target file missing": ("2.0.0", NO_FILE), "target key missing": ("2.0.0", None),
    "target version a number": ("2.0.0", 1), "target file not JSON": ("2.0.0", RAW),
    "own file not JSON": (RAW, "1.0.0"),
}


def write_version(plugin, version):
    if version is NO_FILE:
        return
    manifest = {"name": "worklog"} if version is None else {"name": "worklog", "version": version}
    content = version if version is RAW else json.dumps(manifest).encode()
    sched.write_bytes(os.path.join(plugin, ".claude-plugin", "plugin.json"), content)


class RefreshCase(sched.SchedulingCase):
    def prepare(self, world, own="2.0.0", entry=os.path.join("bin", "worklog")):
        """A copy of the plugin with its own version, in a home without transcripts."""
        world.entry = world.copy_plugin(entry)
        write_version(world.path("cache", "own"), own)
        world.env.update(WORKLOG_NOW=CLOSED_AT)
        return world

    def add_target(self, world, version):
        """Another copy of the plugin, reduced to what the refresh looks at; returns its entry point."""
        plugin = world.path("cache", "other")
        write_version(plugin, version)
        return sched.write_bytes(os.path.join(plugin, "bin", "worklog"), b"#!/bin/sh\nexit 97\n", 0o755)

    def digest(self, world, entry=None):
        return world.run("digest", entry=entry or world.entry)

    def assert_printed_silently(self, done):
        """The digest is on stdout, and neither a line on stderr nor the status tells of the link."""
        self.assertEqual((done.status, done.err), (0, ""))
        self.assertTrue(done.out.startswith("Work digest for "), done.out[:80])

    def assert_repointed(self, world):
        self.assertTrue(os.path.islink(world.link))
        self.assertEqual(os.readlink(world.link), world.entry)
        self.assertEqual(os.listdir(os.path.dirname(world.link)), ["worklog"], "a temporary link was left")


class VersionTest(RefreshCase):
    def digest_over_versions(self, world, versions):
        own, other = versions
        self.prepare(world, own)
        world.set_link(self.add_target(world, other))
        world.before = sched.described(world.link)
        return self.digest(world)

    def test_a_target_with_a_lower_version_is_replaced_and_one_line_is_logged(self):
        for name, world, _versions, done in self.table(REPOINTED, self.digest_over_versions):
            with self.subTest(name):
                self.assert_printed_silently(done)
                self.assert_repointed(world)
                self.assertEqual(len(world.log_lines()), 1, world.log_lines())

    def test_a_target_that_is_not_known_to_be_lower_is_left_alone(self):
        for name, world, _versions, done in self.table(LEFT_ALONE, self.digest_over_versions):
            with self.subTest(name):
                self.assert_printed_silently(done)
                self.assertEqual(sched.described(world.link), world.before)
                self.assertEqual(world.log_lines(), [])


class TargetTest(RefreshCase):
    def test_a_missing_target_is_replaced_without_a_look_at_the_own_version(self):
        for name, own in {"no own version": NO_FILE, "an own version": "0.0.1"}.items():
            with self.subTest(name):
                world = self.prepare(self.world(), own)
                world.set_link(world.path("cache", "gone", "bin", "worklog"))

                self.assert_printed_silently(self.digest(world))

                self.assert_repointed(world)
                self.assertEqual(len(world.log_lines()), 1, world.log_lines())

    def test_a_relative_target_is_read_from_the_directory_of_the_link(self):
        relative = os.path.join("..", "..", "..", "cache", "other", "bin", "worklog")
        for name, (version, is_replaced) in {"equal": ("2.0.0", False), "lower": ("1.0.0", True)}.items():
            with self.subTest(name):
                world = self.prepare(self.world())
                self.add_target(world, version)
                world.set_link(relative)

                self.assert_printed_silently(self.digest(world))

                self.assertEqual(os.readlink(world.link), world.entry if is_replaced else relative)

    def test_the_link_gets_the_real_path_of_an_entry_point_started_through_a_symlink(self):
        world = self.prepare(self.world())
        world.set_link(self.add_target(world, "1.0.0"))
        started = world.path("started")
        os.symlink(world.entry, started)

        self.assert_printed_silently(self.digest(world, entry=started))

        self.assert_repointed(world)

    def test_an_entry_point_that_is_not_bin_worklog_leaves_even_a_link_without_a_target_alone(self):
        for entry in (os.path.join("sbin", "worklog"), os.path.join("bin", "worklog-dev")):
            with self.subTest(entry):
                world = self.prepare(self.world(), entry=entry)
                target = world.path("cache", "gone", "bin", "worklog")
                world.set_link(target)

                self.assert_printed_silently(self.digest(world))

                self.assertEqual(os.readlink(world.link), target)
                self.assertEqual(world.log_lines(), [])

    def test_what_is_not_a_link_to_an_entry_point_is_never_touched_or_created(self):
        def digest_beside(world, kind):
            self.prepare(world)
            if kind == "a file":
                sched.write_bytes(world.link, b"mine", 0o755)
            elif kind == "a directory":
                os.makedirs(world.link)
            elif kind != "nothing":
                world.set_link(kind.replace("ROOT", world.root))
            world.before = sched.described(world.link) if os.path.lexists(world.link) else None
            return self.digest(world)

        kinds = ("nothing", "a file", "a directory", "ROOT/gone/worklog", "ROOT/gone/sbin/worklog",
                 "ROOT/gone/bin/worklog-old")
        for name, world, _kind, done in self.table({kind: kind for kind in kinds}, digest_beside):
            with self.subTest(name):
                self.assert_printed_silently(done)
                found = sched.described(world.link) if os.path.lexists(world.link) else None
                self.assertEqual(found, world.before)
                self.assertEqual(world.log_lines(), [])


class RefreshAndCommandTest(RefreshCase):
    def test_each_command_of_the_report_skill_replaces_a_lower_target(self):
        def run_over_a_lower_target(world, command):
            self.prepare(world)
            world.set_link(self.add_target(world, "1.0.0"))
            return world.run(*command, entry=world.entry, stdin=REPORT_TEXT)

        for name, world, _command, done in self.table(COMMANDS, run_over_a_lower_target):
            with self.subTest(name):
                self.assertEqual((done.status, done.err), (0, ""))
                self.assert_repointed(world)
                self.assertEqual(len(world.log_lines()), 1, world.log_lines())

    def test_a_report_that_failed_is_still_accompanied_by_the_refresh(self):
        world = self.prepare(self.world())  # the copy of the plugin holds no report rules, so a report with work fails
        world.set_link(self.add_target(world, "1.0.0"))
        lines = [kit.user("Tidy the loader module"), kit.assistant("The loader module is tidy.")]
        sched.write_bytes(os.path.join(world.home, ".claude", "projects", "-work-demo", "sess-refresh.jsonl"),
                          "".join(json.dumps(line) + "\n" for line in lines).encode())

        self.assertEqual(world.run("report", entry=world.entry).status, 1)

        self.assert_repointed(world)
        lines = world.log_lines()
        self.assertEqual(len(lines), 2, lines)
        self.assertEqual(len([line for line in lines if " failed: " in line]), 1, lines)

    @sched.needs_permissions
    def test_a_refresh_that_fails_is_logged_and_changes_neither_the_status_nor_the_output(self):
        world = self.prepare(self.world())
        target = self.add_target(world, "1.0.0")
        world.set_link(target)
        os.chmod(os.path.dirname(world.link), 0o500)

        self.assert_printed_silently(self.digest(world))

        self.assertEqual(os.readlink(world.link), target)
        self.assertEqual(len(world.log_lines()), 1, world.log_lines())


if __name__ == "__main__":
    unittest.main()
