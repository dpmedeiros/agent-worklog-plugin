"""`uninstall`: it removes the job of every scheduler and the link, and never the data."""

import os
import unittest

from wl_acc_schedule import BEGIN, END, FOREIGN_TARGETS, Machine, QUESTIONS, SCHEDULERS, UNLOAD_CALLS, read_bytes
from wl_acc_support import AcceptanceCase, make_record, snapshot, write_file

FOREIGN = b"0 1 * * * /bin/true\n"


def plant_every_definition(m):
    for path in [m.plist, *m.units]:
        write_file(path, "an earlier definition\n")
    m.set_table(FOREIGN + BEGIN + b"\n0 9 * * 1 /old/job\n" + END + b"\n")
    m.set_link("/gone/scripts/worklog")


class Uninstall(AcceptanceCase):

    def assert_nothing_left(self, m):
        left = [path for path in (m.link, m.plist, *m.units) if os.path.lexists(path)]
        self.assertEqual(left, [])

    def test_it_undoes_install_keeps_the_data_and_can_be_repeated(self):
        for scheduler in SCHEDULERS:
            with self.subTest(scheduler=scheduler):
                w = self.world()
                w.add_record(make_record(w.tz, "kept", "2026-12-17T09:00:00", "2026-12-17T10:00:00"))
                w.add_report("2026-12-18")
                m = Machine(w)
                installed = m.install(scheduler)
                self.assertEqual(installed.status, 0, installed.stderr)
                data = snapshot(w.worklog)
                self.assertIn("config.json", data)

                run = m.run("uninstall")
                self.assertEqual((run.status, run.stderr), (0, ""))
                self.assert_nothing_left(m)
                self.assert_same_tree(data, snapshot(w.worklog))
                self.assertEqual(run.changing_argv(), UNLOAD_CALLS[scheduler])
                definitions = m.definitions[scheduler]
                self.assertEqual([path for path in run.changing()[0].sees if path in definitions], definitions,
                                 "the job is unloaded before its files go")
                if scheduler == "systemd":
                    self.assertFalse(set(run.changing()[1].sees) & set(definitions), "reload after the removal")
                for text in (w.worklog, m.link, *(definitions or ["cron"])):
                    self.assertIn(text, run.stdout)

                again = m.run("uninstall")
                self.assertEqual((again.status, again.stderr), (0, ""))
                self.assert_same_tree(again.before, again.after)
                self.assertIn(w.worklog, again.stdout)

    def test_it_removes_the_jobs_of_all_schedulers_even_when_none_is_loaded(self):
        m = Machine(self.world())
        plant_every_definition(m)
        run = m.run("uninstall")  # the fakes fail `bootout` and `disable`: nothing was ever loaded
        self.assertEqual(run.status, 0, run.stderr)
        self.assert_nothing_left(m)
        self.assertEqual(read_bytes(m.table), FOREIGN)
        for scheduler, question in QUESTIONS.items():
            self.assert_asked_after_the_failure(run, scheduler, question)

    def assert_asked_after_the_failure(self, run, scheduler, question):
        calls = run.changing_argv()
        self.assertEqual(calls.count(question), 1, calls)
        self.assertLess(calls.index(UNLOAD_CALLS[scheduler][0]), calls.index(question))

    def test_a_job_that_stays_loaded_is_reported_and_everything_else_is_removed(self):
        for scheduler, program, argument in (("launchd", "launchctl", "bootout"), ("systemd", "systemctl", "disable")):
            with self.subTest(scheduler=scheduler):
                m = Machine(self.world())
                self.assertEqual(m.install(scheduler).status, 0)
                m.set_table(FOREIGN + BEGIN + b"\n0 9 * * 1 /old/job\n" + END + b"\n")
                m.fail(program, argument)
                run = m.run("uninstall")
                self.assertEqual(run.status, 1)
                self.assertIn(argument, run.stderr)
                self.assert_asked_after_the_failure(run, scheduler, QUESTIONS[scheduler])
                self.assert_nothing_left(m)
                self.assertEqual(read_bytes(m.table), FOREIGN)

    def test_files_are_removed_when_the_scheduler_programs_are_gone(self):
        m = Machine(self.world(), ())
        plant_every_definition(m)
        run = m.run("uninstall")
        self.assertEqual(run.status, 0, run.stderr)
        self.assert_nothing_left(m)

    def test_a_failing_part_is_reported_and_does_not_stop_the_others(self):
        m = Machine(self.world())
        plant_every_definition(m)
        m.fail("crontab", "-")
        run = m.run("uninstall")
        self.assertEqual(run.status, 1)
        self.assertIn("crontab", run.stderr)
        self.assertNotIn("usage:", run.stderr)
        self.assert_nothing_left(m)

    def test_something_else_at_the_link_path_stays(self):
        w = self.world()
        m = Machine(w)
        tool = write_file(os.path.join(w.run, "other", "tool"), "someone's program\n", 0o755)
        write_file(m.link, "someone's file\n", 0o755)
        with self.subTest(case="regular file"):
            run = m.run("uninstall")
            self.assertEqual(run.status, 0, run.stderr)
            self.assert_same_tree(run.before, run.after)
        m.set_link(tool)
        with self.subTest(case="link to another program"):
            run = m.run("uninstall")
            self.assertEqual(run.status, 0, run.stderr)
            self.assert_same_tree(run.before, run.after)
        for name in FOREIGN_TARGETS:
            with self.subTest(case=name):
                m.set_link("/gone/" + name)
                run = m.run("uninstall")
                self.assertEqual(run.status, 0, run.stderr)
                self.assert_same_tree(run.before, run.after)
        with self.subTest(case="directory"):
            os.remove(m.link)
            os.mkdir(m.link)
            run = m.run("uninstall")
            self.assertEqual(run.status, 0, run.stderr)
            self.assert_same_tree(run.before, run.after)

    def test_after_it_another_scheduler_can_be_installed(self):
        m = Machine(self.world())
        steps = [("install", "--scheduler", "launchd"), ("uninstall",), ("install", "--scheduler", "systemd"),
                 ("uninstall",), ("install", "--scheduler", "cron")]
        for step in steps:
            run = m.run(*step)
            self.assertEqual((run.status, run.stderr), (0, ""), step)
        self.assertEqual([path for path in (m.plist, *m.units) if os.path.lexists(path)], [])
        self.assertEqual(len(m.cron_block()[1]), 4)


if __name__ == "__main__":
    unittest.main()
