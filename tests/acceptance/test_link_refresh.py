"""~/.local/bin/worklog follows a plugin update.

`weekly` starts with a link step: in the plugin cache, `<...>/worklog/<version>/`, it points the link at the highest
valid newer version beside its own. `digest`, `report` and `save` are started from the skill's own copy and
move a link whose target is missing or older to that copy.
"""

import os
import unittest

from wl_acc_schedule import FOREIGN_TARGETS, Machine, cached_plugin, versioned_plugin
from wl_acc_support import AcceptanceCase, read_file, write_file

WEEK = "2026-12-18.md"
MODEL_REPORT = "- Shipped the planned reporting work.\n"


class LinkCase(AcceptanceCase):

    def add_work(self, w):
        w.add_transcript("-work-alpha", "s", w.transcript().user("Build the exporter", "2026-12-17T10:00:00"),
                         "2026-12-17T10:00:00")

    def log_lines(self, m):
        path = os.path.join(m.logs, "worklog.log")
        return read_file(path).splitlines() if os.path.exists(path) else []

    def run_and_log(self, m, *args, **step):
        """Run a command; returns (the Run, the log lines it added)."""
        before = len(self.log_lines(m))
        run = m.run(*args, **step)
        return run, self.log_lines(m)[before:]

    def assert_link(self, m, target):
        self.assertEqual(os.path.realpath(m.link), os.path.realpath(target))
        self.assertEqual(os.listdir(os.path.dirname(m.link)), ["worklog"], "no temporary link is left")


class LinkStep(LinkCase):
    """`weekly`, started through the link as the scheduler starts it."""

    def machine(self, *versions, running="0.9.0"):
        """A cache with these versions; the link names `running`, and `weekly` runs from there."""
        w = self.world()
        self.trees = {version: cached_plugin(w, version, version) for version in (running, *versions)}
        self.cache = os.path.join(w.base, "cache", "worklog")
        m = Machine(w, entry=self.trees[running])
        m.set_link(self.trees[running])
        return m

    def damage_newer_versions(self, m):
        """Higher versions that must not be chosen, each for one reason."""
        cached_plugin(m.w, "0.20.0", "0.5.0")  # the directory is not named for its manifest's version
        cached_plugin(m.w, "0.21.0", "0.21.0")
        write_file(os.path.join(self.cache, "0.21.0", ".orphaned_at"), "1\n")
        os.remove(cached_plugin(m.w, "0.22.0", "0.22.0"))
        linked = cached_plugin(m.w, "0.23.0", "0.23.0")
        os.remove(linked)
        os.symlink(self.trees["0.9.0"], linked)  # not a regular file
        cached_plugin(m.w, "0.24.0", "0.24.0")
        for manifest in (os.path.join(".claude-plugin", "plugin.json"), "plugin.json"):
            os.remove(os.path.join(self.cache, "0.24.0", manifest))
        cached_plugin(m.w, "0.25.0", "0.25.0", parent="elsewhere")
        os.symlink(os.path.join(m.w.base, "cache", "elsewhere", "0.25.0"), os.path.join(self.cache, "0.25.0"))
        write_file(os.path.join(self.cache, "0.26.0"), "a file\n")

    def test_the_link_moves_to_the_highest_valid_newer_version_and_only_once(self):
        m = self.machine("0.8.0", "0.10.0", "0.9.5")
        self.damage_newer_versions(m)
        run, log = self.run_and_log(m, "weekly", entry=m.link)
        self.assertEqual((run.status, run.stdout, run.stderr),
                         (0, os.path.join(m.w.worklog, "reports", WEEK) + "\n", ""))
        self.assert_link(m, self.trees["0.10.0"])
        self.assertEqual(len(log), 1, log)
        self.assertIn("0.10.0", log[0])

        again, log = self.run_and_log(m, "weekly", entry=m.link)  # this is the new version
        self.assertEqual((again.status, log), (0, []))
        self.assert_link(m, self.trees["0.10.0"])

    def test_the_link_stays_when_no_newer_version_is_valid(self):
        m = self.machine("0.8.0")
        self.damage_newer_versions(m)
        target = os.readlink(m.link)
        run, log = self.run_and_log(m, "weekly", entry=m.link)
        self.assertEqual((run.status, log, os.readlink(m.link)), (0, [], target))

    def test_the_link_moves_whether_or_not_there_is_a_report_to_write(self):
        cases = {"the report exists": (True, True, 0, 1), "the model fails": (False, False, 1, 2),
                 "a report is written": (False, True, 0, 1)}
        for name, (exists, works, status, lines) in cases.items():
            with self.subTest(case=name):
                m = self.machine("0.10.0")
                self.add_work(m.w)
                if exists:
                    m.w.add_report("2026-12-18")
                if not works:
                    m.w.set_reply(status=1)
                run, log = self.run_and_log(m, "weekly", entry=m.link)
                self.assertEqual((run.status, len(log)), (status, lines), log)
                self.assert_link(m, self.trees["0.10.0"])
                self.assertEqual("worklog/reports/" + WEEK in run.after, works)

    def test_a_link_that_cannot_be_moved_is_logged_and_the_report_is_still_made(self):
        if os.geteuid() == 0:
            self.skipTest("a root user can write into a directory without permissions")
        m = self.machine("0.10.0")
        self.add_work(m.w)
        directory = os.path.dirname(m.link)
        os.chmod(directory, 0o500)
        self.addCleanup(os.chmod, directory, 0o700)
        run, log = self.run_and_log(m, "weekly", entry=m.link)
        self.assertEqual((run.status, len(log)), (0, 1), log)
        self.assertEqual(run.after["worklog/reports/" + WEEK].content, MODEL_REPORT)
        self.assert_link(m, self.trees["0.9.0"])

    def test_the_cache_may_be_reached_through_another_path(self):
        m = self.machine("0.10.0")
        alias = os.path.join(m.w.base, "alias")
        os.symlink(os.path.join(m.w.base, "cache"), alias)
        m.set_link(os.path.join(alias, "worklog", "0.9.0", "scripts", "worklog"))
        self.assertEqual(self.run_and_log(m, "weekly", entry=m.link)[0].status, 0)
        self.assert_link(m, self.trees["0.10.0"])

    def test_nothing_but_a_link_into_the_own_cache_is_touched(self):
        m = self.machine("0.10.0")
        w, own = m.w, self.trees["0.9.0"]
        tool = write_file(os.path.join(w.run, "other", "tool"), "someone's program\n", 0o755)
        clone = versioned_plugin(w, "clone", "0.1.0")
        for name, target in (("another program", tool), ("a development clone", clone),
                             ("a dangling link elsewhere", "/gone/0.8.0/scripts/worklog"),
                             *((name, os.path.join(self.cache, "0.9.0", name)) for name in FOREIGN_TARGETS)):
            with self.subTest(link=name):
                m.set_link(target)
                _run, log = self.run_and_log(m, "weekly", entry=own)
                self.assertEqual((os.readlink(m.link), log), (target, []))
        with self.subTest(link="none"):
            os.remove(m.link)
            self.run_and_log(m, "weekly", entry=own)
            self.assertFalse(os.path.lexists(m.link), "a missing link is never created")
        with self.subTest(link="a regular file"):
            write_file(m.link, "someone's file\n", 0o755)
            self.run_and_log(m, "weekly", entry=own)
            self.assertEqual(read_file(m.link), "someone's file\n")

    def test_a_copy_that_is_not_in_a_plugin_cache_leaves_the_link_alone(self):
        w = self.world()
        m = Machine(w)
        cases = {
            "the parent has another name": (cached_plugin(w, "0.9.0", "0.9.0", parent="other"),
                                            cached_plugin(w, "0.10.0", "0.10.0", parent="other")),
            "the directory is not its version": (cached_plugin(w, "main", "0.9.0"),
                                                 cached_plugin(w, "0.10.0", "0.10.0")),
        }
        for name, (running, _newer) in cases.items():
            with self.subTest(case=name):
                m.set_link(running)
                _run, log = self.run_and_log(m, "weekly", entry=m.link)
                self.assertEqual((os.readlink(m.link), log), (running, []))


class LinkRefresh(LinkCase):

    def setUp(self):
        self.w = self.world()
        self.trees = {name: versioned_plugin(self.w, name, version) for name, version in (
            ("own", "0.10.0"), ("older", "0.9.0"), ("same", "0.10.0"), ("unversioned", None))}
        self.m = Machine(self.w, entry=self.trees["own"])

    def request(self, command="digest", **step):
        run, log = self.run_and_log(self.m, command, stdin="- Mine\n", **step)
        self.assertEqual((run.status, run.stderr), (0, ""))
        return run, log

    def test_a_dangling_or_older_link_is_moved_and_every_other_one_is_left_alone(self):
        self.request()
        self.assertFalse(os.path.lexists(self.m.link), "a missing link is never created")

        tool = write_file(os.path.join(self.w.run, "other", "tool"), "someone's program\n", 0o755)
        own, older = self.trees["own"], self.trees["older"]
        cases = (("target is gone", "/gone/0.8.0/scripts/worklog", own, own),
                 ("0.9.0 to 0.10.0", older, own, own),
                 ("equal version", self.trees["same"], own, self.trees["same"]),
                 ("0.10.0 stays when 0.9.0 runs", own, older, own),
                 ("target without a version", self.trees["unversioned"], own, self.trees["unversioned"]),
                 ("another program", tool, own, tool),
                 ("another program that is gone", "/gone/tool", own, "/gone/tool"),
                 *((name, "/gone/" + name, own, "/gone/" + name) for name in FOREIGN_TARGETS))
        for name, target, running, expected in cases:
            with self.subTest(case=name):
                self.m.set_link(target)
                _run, log = self.request(entry=running)
                self.assertEqual(os.readlink(self.m.link), expected)
                self.assertEqual(os.listdir(os.path.dirname(self.m.link)), ["worklog"], "no temporary link is left")
                self.assertEqual(len(log), 1 if expected != target else 0, log)

        with self.subTest(case="regular file"):
            os.remove(self.m.link)
            write_file(self.m.link, "someone's file\n", 0o755)
            self.request()
            self.assertEqual(read_file(self.m.link), "someone's file\n")
        with self.subTest(case="directory"):
            os.remove(self.m.link)
            os.mkdir(self.m.link)
            self.request()
            self.assertEqual((os.path.islink(self.m.link), os.listdir(self.m.link)), (False, []))

    def test_every_command_of_the_skill_moves_the_link(self):
        for command in ("digest", "report", "save"):
            for target in (self.trees["older"], "/gone/0.8.0/scripts/worklog"):
                with self.subTest(command=command, target=target):
                    self.m.set_link(target)
                    self.request(command)
                    self.assert_link(self.m, self.trees["own"])

    def test_a_link_that_cannot_be_moved_is_logged_and_the_request_is_answered(self):
        if os.geteuid() == 0:
            self.skipTest("a root user can write into a directory without permissions")
        self.m.set_link(self.trees["older"])
        directory = os.path.dirname(self.m.link)
        os.chmod(directory, 0o500)
        self.addCleanup(os.chmod, directory, 0o700)
        run, log = self.request()
        self.assertTrue(run.stdout.startswith("Work digest for "))
        self.assertEqual(os.readlink(self.m.link), self.trees["older"])
        self.assertEqual(len(log), 1, "the failure is logged once")


if __name__ == "__main__":
    unittest.main()
