"""The link step at the start of every `weekly` run: from its own place in the plugin cache,
`<marketplace>/worklog/<version>/`, the job moves `~/.local/bin/worklog` to the highest newer version beside it.

Each case starts from one layout in which the link would move to 0.2.0 and changes one thing. The week that closed last
already has its report, so the runs do nothing but the link step, unless a test says otherwise.
"""

import json
import os
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import scheduling_kit as sched  # noqa: E402

CACHE = os.path.join("cache", "market", "worklog")
AT = "2026-12-22T12:00:00"
REPORT = os.path.join("reports", "2026-12-18.md")
ENTRY = os.path.join("bin", "worklog")
MANIFEST = os.path.join(".claude-plugin", "plugin.json")


def write_manifest(world, directory, version):
    content = json.dumps({"name": "worklog", "version": version}).encode()
    sched.write_bytes(world.path(directory, MANIFEST), content)


def add_version(world, name, version=None, parent=CACHE):
    """A version of the plugin reduced to what the link step looks at; returns its directory."""
    directory = os.path.join(parent, name)
    write_manifest(world, directory, version or name)
    sched.write_bytes(world.path(directory, ENTRY), b"#!/bin/sh\nexit 97\n", 0o755)
    return directory


def install_own(world, directory, version="0.1.0"):
    """The running copy, at `directory`, with the link on it."""
    if os.path.lexists(world.link):
        os.remove(world.link)
    world.entry = world.copy_plugin(directory=directory)
    write_manifest(world, directory, version)
    world.set_link(world.entry)


def relink(world, target):
    if os.path.lexists(world.link):
        os.remove(world.link)
    if target is not None:
        world.set_link(target)


def move_own(world, directory, version="0.1.0"):
    """Run from another place instead, with the version 0.2.0 beside it there too."""
    install_own(world, directory, version)
    add_version(world, "0.2.0", parent=os.path.dirname(directory))


def replace_entry(world, make):
    entry = world.path(CACHE, "0.2.0", ENTRY)
    os.remove(entry)
    make(entry)


def link_through_an_alias(world):
    os.symlink(world.path("cache"), world.path("alias"))
    relink(world, world.path("alias", "market", "worklog", "0.1.0", ENTRY))


def add_orphan(world, name):
    sched.write_bytes(world.path(add_version(world, name), ".orphaned_at"), b"")


def add_linked_directory(world, name):
    """A usable version whose directory in the cache is a symlink."""
    os.symlink(world.path(add_version(world, name, parent="elsewhere")), world.path(CACHE, name))


def link_to_a_file(world):
    relink(world, None)
    sched.write_bytes(world.link, b"mine", 0o755)


# Each changes the layout; the link must then name the given version.
MOVED = {
    "one newer version": (lambda world: None, "0.2.0"),
    "versions compared as numbers":
        (lambda world: [add_version(world, name) for name in ("0.10.0", "0.9.0")], "0.10.0"),
    "an orphan above it": (lambda world: add_orphan(world, "0.3.0"), "0.2.0"),
    "a directory above it that is not named for its version":
        (lambda world: add_version(world, "0.3.0", version="0.4.0"), "0.2.0"),
    "a symlink to a version above it": (lambda world: add_linked_directory(world, "0.3.0"), "0.2.0"),
    "a link to a version that is gone":
        (lambda world: relink(world, world.path(CACHE, "0.0.9", ENTRY)), "0.2.0"),
    "a link that reaches the cache through another symlink": (link_through_an_alias, "0.2.0"),
}
# Each breaks one condition; the link must stay as it is.
LEFT_ALONE = {
    "no newer version": lambda world: shutil.rmtree(world.path(CACHE, "0.2.0")),
    "only the same and older versions beside it":
        lambda world: (shutil.rmtree(world.path(CACHE, "0.2.0")), add_version(world, "0.0.9"),
                       add_version(world, "0.1", version="0.1")),
    "own directory not named for its version": lambda world: move_own(world, os.path.join(CACHE, "clone")),
    "own directory named for another version": lambda world: move_own(world, os.path.join(CACHE, "0.1.1")),
    "parent with another name": lambda world: move_own(world, os.path.join("cache", "market", "plugins", "0.1.0")),
    "parent with a longer name": lambda world: move_own(world, os.path.join("cache", "market", "worklog-dev", "0.1.0")),
    "a development clone while the link names an older version": lambda world: (
        install_own(world, os.path.join("projects", "agent-worklog-plugin"), "0.3.0"),
        relink(world, world.path(add_version(world, "0.1.0", parent="elsewhere"), ENTRY))),
    "the newer version is an orphan": lambda world: add_orphan(world, "0.2.0"),
    "the newer version is not named for its version": lambda world: add_version(world, "0.2.0", version="0.2.1"),
    "the newer version has no manifest": lambda world: os.remove(world.path(CACHE, "0.2.0", MANIFEST)),
    "the newer version has no entry point": lambda world: replace_entry(world, lambda entry: None),
    "the newer entry point is not executable": lambda world: os.chmod(world.path(CACHE, "0.2.0", ENTRY), 0o644),
    "the newer entry point is a directory": lambda world: replace_entry(world, os.mkdir),
    "the newer entry point is a symlink":
        lambda world: replace_entry(world, lambda entry: os.symlink(world.entry, entry)),
    "the link names a plugin elsewhere":
        lambda world: relink(world, world.path(add_version(world, "0.1.0", parent="elsewhere/worklog"), ENTRY)),
    "the link names a neighbour whose name only starts alike":
        lambda world: relink(world, world.path(add_version(world, "0.1.0", parent=CACHE + "-old"), ENTRY)),
    "the link names another file of the plugin":
        lambda world: relink(world, world.path(CACHE, "0.1.0", "bin", "other")),
    "no link": lambda world: relink(world, None),
    "a file in place of the link": link_to_a_file,
}


class SiblingCase(sched.SchedulingCase):
    def prepare(self, world):
        world.env.update(WORKLOG_NOW=AT)
        sched.write_bytes(os.path.join(world.data, REPORT), b"- Edited by hand\n")
        install_own(world, os.path.join(CACHE, "0.1.0"))
        add_version(world, "0.2.0")
        return world

    def assert_moved(self, world, version):
        self.assertTrue(os.path.islink(world.link))
        self.assertEqual(os.path.realpath(world.link), world.path(CACHE, version, ENTRY))
        self.assertEqual(os.listdir(os.path.dirname(world.link)), ["worklog"], "a temporary link was left")
        self.assertEqual(len(world.log_lines()), 1, world.log_lines())


class LinkStepTest(SiblingCase):
    def test_the_link_moves_to_the_highest_usable_newer_version_and_one_line_is_logged(self):
        def run_after(world, case):
            case[0](self.prepare(world))
            return world.run("weekly", entry=world.entry)

        for name, world, (_change, version), done in self.table(MOVED, run_after):
            with self.subTest(name):
                self.assertEqual((done.status, done.err), (0, ""))
                self.assert_moved(world, version)

    def test_the_link_stays_when_one_condition_is_not_met(self):
        def run_after(world, change):
            change(self.prepare(world))
            world.before = sched.described(world.link) if os.path.lexists(world.link) else None
            return world.run("weekly", entry=world.entry)

        for name, world, _change, done in self.table(LEFT_ALONE, run_after):
            with self.subTest(name):
                self.assertEqual((done.status, done.err), (0, ""))
                self.assertEqual(sched.described(world.link) if os.path.lexists(world.link) else None, world.before)
                self.assertEqual(world.log_lines(), [])

    def test_a_run_that_writes_no_report_changes_nothing_but_the_link_and_the_log(self):
        world = self.prepare(self.world())

        done = world.run("weekly", entry=world.entry)

        self.assertEqual(done, (0, "", ""))
        self.assert_moved(world, "0.2.0")
        self.assertEqual(sched.read_bytes(os.path.join(world.data, REPORT)), b"- Edited by hand\n")
        self.assertEqual(sorted(os.listdir(world.data)), ["logs", "reports"])

    def test_a_run_through_the_link_moves_it_and_still_writes_the_missing_report(self):
        world = self.prepare(self.world())
        os.remove(os.path.join(world.data, REPORT))

        done = world.run("weekly", entry=world.link)

        self.assertEqual((done.status, done.err), (0, ""))
        self.assert_moved(world, "0.2.0")
        self.assertIn(b"No work sessions", sched.read_bytes(os.path.join(world.data, REPORT)))

    @sched.needs_permissions
    def test_a_link_step_that_fails_is_logged_and_the_report_is_still_made(self):
        world = self.prepare(self.world())
        os.remove(os.path.join(world.data, REPORT))
        os.chmod(os.path.dirname(world.link), 0o500)

        done = world.run("weekly", entry=world.entry)

        self.assertEqual(done.status, 0, done.err[-400:])
        self.assertIn(b"No work sessions", sched.read_bytes(os.path.join(world.data, REPORT)))
        self.assertEqual(os.readlink(world.link), world.entry)
        self.assertEqual(len(world.log_lines()), 1, world.log_lines())

    def test_the_commands_of_a_request_do_not_look_for_a_newer_version_beside_their_own(self):
        commands = {"digest": ("digest",), "save": ("save",), "report": ("report",)}

        def run_command(world, command):
            self.prepare(world)
            return world.run(*command, entry=world.entry, stdin=b"- Tidied the loader module\n")

        for name, world, _command, done in self.table(commands, run_command):
            with self.subTest(name):
                self.assertEqual((done.status, done.err), (0, ""))
                self.assertEqual(os.readlink(world.link), world.entry)


if __name__ == "__main__":
    unittest.main()
