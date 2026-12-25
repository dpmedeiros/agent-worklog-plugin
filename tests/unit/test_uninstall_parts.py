"""`uninstall` when one part fails or a program is missing: the other parts are still removed."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import scheduling_kit as sched  # noqa: E402

Outcome = sched.Outcome
FOREIGN = b"0 1 * * * backup\n"
BOOTOUT = "bootout gui/%d/%s" % (os.getuid(), sched.LABEL)
IS_LOADED = "print gui/%d/%s" % (os.getuid(), sched.LABEL)
DISABLE = "--user disable --now worklog-weekly.timer"
IS_ACTIVE = "--user is-active worklog-weekly.timer"
RELOAD = "--user daemon-reload"


class UninstallCase(sched.SchedulingCase):
    def plant(self, world, outcomes=None, programs=sched.SCHEDULERS):
        """A definition of every scheduler, the link and data, as earlier installs could have left them."""
        for scheduler in programs:
            world.add_scheduler(scheduler, (outcomes or {}).get(scheduler))
        for path in (world.plist, world.service, world.timer):
            sched.write_bytes(path, b"demo")
        sched.write_bytes(world.table, FOREIGN + sched.OLD_BLOCK)
        world.set_link(world.path("gone", sched.ENTRY))
        sched.write_bytes(world.config, b'{"claude_bin": "/x/claude"}')
        sched.write_bytes(os.path.join(world.data, "sessions", "2026", "12", "2026-12-14-demo.json"), b"{}")
        world.data_before = self.data_files(world)
        return world

    def data_files(self, world):
        return {path: entry for path, entry in world.snapshot().items()
                if path.startswith("data" + os.sep) and not path.startswith(os.path.join("data", "logs"))}

    def assert_left(self, world, *definitions):
        """Only the named definitions are left; the link is gone and the data is as it was."""
        self.assertEqual(world.definitions(), list(definitions))
        self.assertFalse(os.path.lexists(world.link), "the link is still there")
        self.assertEqual(self.data_files(world), world.data_before)


class FailingPartTest(UninstallCase):
    def test_a_failing_crontab_or_reload_is_reported_and_every_other_part_is_removed(self):
        cases = {
            "crontab cannot be read": ({"cron": {"-l": Outcome(1, "not allowed\n")}}, "crontab", ["cron"]),
            "crontab cannot be written": ({"cron": {"-": Outcome(1, "disk full\n")}}, "crontab", ["cron"]),
            "the reload fails": ({"systemd": {"--user daemon-reload": Outcome(1, "no bus\n")}}, "systemctl", []),
        }

        def uninstall_with(world, case):
            return self.plant(world, case[0]).run("uninstall")

        for name, world, (_outcomes, program, left), done in self.table(cases, uninstall_with):
            with self.subTest(name):
                self.assert_reported(done, program)
                self.assert_left(world, *left)
                self.assertTrue(sched.read_bytes(world.table).startswith(FOREIGN))
                self.assertIn(world.data, done.out)
                if name == "crontab cannot be read":
                    self.assertNotIn(["-"], world.calls("cron"))

    @sched.needs_permissions
    def test_a_file_that_cannot_be_removed_is_reported_and_every_other_part_is_removed(self):
        world = self.plant(self.world())
        os.chmod(os.path.dirname(world.plist), 0o500)

        done = world.run("uninstall")

        self.assert_reported(done, world.plist)
        self.assert_left(world, "launchd")

    def test_a_job_that_is_not_loaded_is_no_failure(self):
        world = self.plant(self.world(), {
            "launchd": {BOOTOUT: Outcome(3, "Boot-out failed: 3: No such process\n"), IS_LOADED: Outcome(113)},
            "systemd": {DISABLE: Outcome(1, "Failed to disable unit: Unit worklog-weekly.timer does not exist\n"),
                        IS_ACTIVE: Outcome(3, out="inactive\n")}})

        self.assert_ok(world.run("uninstall"))

        self.assert_left(world)
        self.assertEqual(world.calls("launchd"), [BOOTOUT.split(), IS_LOADED.split()])
        self.assertEqual(world.calls("systemd"), [DISABLE.split(), IS_ACTIVE.split(), RELOAD.split()])

    def test_a_job_that_is_still_loaded_is_reported_and_every_part_is_removed(self):
        cases = {"launchd": (BOOTOUT, "bootout"), "systemd": (DISABLE, "disable")}
        for scheduler, (line, verb) in cases.items():
            with self.subTest(scheduler):
                world = self.plant(self.world(), {scheduler: {line: Outcome(5, "demo failure\n")}})

                done = world.run("uninstall")

                self.assert_reported(done, sched.PROGRAMS[scheduler], verb)
                self.assert_left(world)

    def test_no_question_is_asked_after_a_successful_unload(self):
        world = self.plant(self.world())

        self.assert_ok(world.run("uninstall"))

        self.assertEqual(world.calls("launchd"), [BOOTOUT.split()])
        self.assertEqual(world.calls("systemd"), [DISABLE.split(), RELOAD.split()])

    def test_a_question_that_cannot_be_asked_counts_as_not_loaded(self):
        world = self.plant(self.world(), {"launchd": {BOOTOUT: Outcome(5, "demo failure\n", breaks=True)}})

        self.assert_ok(world.run("uninstall"))

        self.assert_left(world)
        self.assertEqual(world.calls("launchd"), [BOOTOUT.split()])


class MissingProgramTest(UninstallCase):
    def test_files_of_a_scheduler_whose_program_is_missing_are_removed(self):
        world = self.plant(self.world(), programs=("cron",))

        self.assert_ok(world.run("uninstall"))

        self.assert_left(world)

    def test_nothing_installed_and_no_scheduler_program_is_a_success(self):
        world = self.world()
        before = world.snapshot()

        done = world.run("uninstall")

        self.assert_ok(done)
        self.assertIn(world.data, done.out)
        self.assertEqual(world.snapshot(), before)


class ForeignLinkTest(UninstallCase):
    def test_what_is_not_a_link_to_an_entry_point_stays(self):
        def uninstall_beside(world, target):
            self.plant(world)
            os.remove(world.link)
            if target is None:
                sched.write_bytes(world.link, b"mine")
            else:
                world.set_link(target)
            world.before = sched.described(world.link)
            return world.run("uninstall")

        cases = {"another program": "/x/scripts/worklog-old", "not in scripts": "/x/worklog",
                 "in sbin": "/x/sbin/worklog", "a file": None}
        for name, world, _target, done in self.table(cases, uninstall_beside):
            with self.subTest(name):
                self.assert_ok(done)
                self.assertEqual(sched.described(world.link), world.before)
                self.assertEqual(world.definitions(), [])


if __name__ == "__main__":
    unittest.main()
