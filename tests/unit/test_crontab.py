"""How `install` and `uninstall` read the user's crontab and what they leave of it."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import scheduling_kit as sched  # noqa: E402

Outcome = sched.Outcome
BEGIN, END, OLD_BLOCK = sched.BEGIN, sched.END, sched.OLD_BLOCK
FOREIGN = {
    "ordinary lines": b"MAILTO=demo\n\n# notes\n0 1 * * * backup\n",
    "no final newline": b"0 1 * * * backup\n0 2 * * * last",
    "CRLF lines": b"MAILTO=demo\r\n0 1 * * * backup\r\n",
    "bytes that are not UTF-8": b"# caf\xe9 \xff\xfe\n0 1 * * * backup\n",
    "characters that split a line in Python only": b"# a\x0bb\x0cc\x1cd\xc2\x85e\xe2\x80\xa8f\rg\n0 1 * * * backup\n",
    "blank lines at both ends": b"\n \t\n0 1 * * * backup\n\n\n",
    "lines that resemble the markers": b"# BEGIN worklog-weekly-old\necho '# BEGIN worklog-weekly'\n"
                                       b"# END worklog-weekly-old\n# BEGIN worklog\n",
}
BROKEN = {
    "a block without an end": b"0 1 * * * backup\n" + BEGIN + b"\n0 0 * * * old job\n0 2 * * * mine\n",
    "an end before the beginning": END + b"\n0 1 * * * backup\n" + BEGIN + b"\n",
    "an end without a beginning": b"0 1 * * * backup\n" + END + b"\n",
    "two blocks": OLD_BLOCK + b"0 1 * * * backup\n" + OLD_BLOCK,
    "a beginning inside a block": BEGIN + b"\n0 0 * * * old job\n" + OLD_BLOCK,
}
UNREADABLE = {
    "not allowed": Outcome(1, "You (demo) are not allowed to use this program (crontab)\n"),
    "a silent failure": Outcome(1), "the wording on stdout only": Outcome(1, out="no crontab for demo\n"),
    "a table and a failure": Outcome(2, "read error\n", "0 1 * * * backup\n"),
}


def without_block(table):
    """The table with its one block cut out, whatever is in the block."""
    start = table.index(BEGIN + b"\n")
    end = table.index(b"\n" + END, start) + 1 + len(END)
    return table[:start] + table[end:][1:]


class CrontabCase(sched.SchedulingCase):
    def with_table(self, world, table):
        world.add_scheduler("cron")
        sched.write_bytes(world.table, table)
        world.before = world.snapshot()
        return world

    def assert_foreign_lines(self, found, original):
        """Byte for byte; a last line that had no newline may have got one."""
        allowed = [original] if original.endswith(b"\n") else [original, original + b"\n"]
        self.assertIn(found, allowed)


class ForeignLinesTest(CrontabCase):
    def test_foreign_lines_survive_an_install_and_an_uninstall_byte_for_byte(self):
        def install_then_uninstall(world, table):
            self.with_table(world, table)
            done = [world.run("install", "--scheduler", "cron")]
            world.installed_table = sched.read_bytes(world.table)
            return done + [world.run("uninstall")]

        for name, world, table, done in self.table(FOREIGN, install_then_uninstall):
            with self.subTest(name):
                for step in done:
                    self.assert_ok(step)
                self.assertEqual(len(sched.cron_block(world.installed_table).splitlines()), 4)
                self.assert_foreign_lines(without_block(world.installed_table), table)
                self.assert_foreign_lines(sched.read_bytes(world.table), table)

    def test_an_existing_block_is_replaced_and_the_lines_around_it_stay(self):
        before, after = b"0 1 * * * caf\xe9\r\n", b"\n0 2 * * * last"
        for name, tail in {"in the middle": after, "at the end": b""}.items():
            with self.subTest(name):
                world = self.with_table(self.world(), before + OLD_BLOCK + tail)

                self.assert_ok(world.run("install", "--scheduler", "cron"))

                table = sched.read_bytes(world.table)
                self.assertNotIn(b"old job", table)
                self.assertEqual(len(sched.cron_block(table).splitlines()), 4)
                self.assert_foreign_lines(without_block(table), before + tail)

    def test_a_block_with_no_newline_after_its_end_is_still_a_block(self):
        world = self.with_table(self.world(), b"0 1 * * * backup\n" + OLD_BLOCK.rstrip(b"\n"))

        self.assert_ok(world.run("uninstall"))

        self.assertEqual(sched.read_bytes(world.table), b"0 1 * * * backup\n")


class BrokenBlockTest(CrontabCase):
    def test_an_unfinished_or_a_second_block_refuses_the_install(self):
        def install_over(world, table):
            return self.with_table(world, table).run("install", "--scheduler", "cron")

        for name, world, _table, done in self.table(BROKEN, install_over):
            with self.subTest(name):
                self.assert_refused(world, done, world.before, "crontab")

    def test_an_unfinished_or_a_second_block_is_left_by_an_uninstall_that_reports_it(self):
        def uninstall_over(world, table):
            return self.with_table(world, table).run("uninstall")

        for name, world, table, done in self.table(BROKEN, uninstall_over):
            with self.subTest(name):
                self.assert_reported(done, "crontab")
                self.assertEqual(sched.read_bytes(world.table), table)
                self.assertEqual(world.changing_calls(), [])


class SecondReadTest(CrontabCase):
    """The crontab changes between the checks of `install` and its write."""

    BEFORE = b"0 1 * * * backup\n"

    def test_an_edit_made_after_the_checks_is_kept_and_the_last_read_comes_right_before_the_write(self):
        edits = {"other lines": b"0 3 * * * new\n# caf\xe9\n", "a block among them": b"0 3 * * * new\n" + OLD_BLOCK}
        for name, edited in edits.items():
            with self.subTest(name):
                world = self.with_table(self.world(), self.BEFORE)
                sched.write_bytes(world.later_table, edited)

                self.assert_ok(world.run("install", "--scheduler", "cron"))

                table = sched.read_bytes(world.table)
                self.assertEqual(len(sched.cron_block(table).splitlines()), 4)
                self.assertEqual(without_block(table), edited.replace(OLD_BLOCK, b""))
                self.assertEqual(world.calls("cron")[-2:], [["-l"], ["-"]])

    def test_a_second_read_that_fails_or_shows_a_broken_block_is_reported_and_nothing_is_written_to_the_table(self):
        cases = {"a failure": None, "a broken block": BROKEN["a block without an end"]}
        for name, edited in cases.items():
            with self.subTest(name):
                world = self.with_table(self.world(), self.BEFORE)
                sched.write_bytes(world.denied_later if edited is None else world.later_table, edited or b"")

                done = world.run("install", "--scheduler", "cron")

                self.assert_reported(done, "crontab")
                self.assertEqual(len(done.err.splitlines()), 1, done.err)
                self.assertNotIn(["-"], world.calls("cron"))
                self.assertEqual(sched.read_bytes(world.table), self.BEFORE if edited is None else edited)
                self.assertTrue(os.path.isfile(world.config), "what was written before should stay")
                self.assertTrue(os.path.islink(world.link), "what was written before should stay")


class OtherSchedulerTest(CrontabCase):
    """What the crontab means to an install with systemd: only a complete block is another scheduler's job."""

    WITHOUT_A_COMPLETE_BLOCK = ("a block without an end", "an end before the beginning", "an end without a beginning")

    def test_a_crontab_without_a_complete_block_does_not_refuse_the_install_and_is_not_written(self):
        cases = {name: (BROKEN[name], None) for name in self.WITHOUT_A_COMPLETE_BLOCK}
        cases.update({name: (b"", {"-l": outcome}) for name, outcome in UNREADABLE.items()})

        def install_beside(world, case):
            table, outcomes = case
            self.with_table(world, table)
            world.add_scheduler("cron", outcomes).add_scheduler("systemd")
            return world.run("install", "--scheduler", "systemd")

        for name, world, (table, _outcomes), done in self.table(cases, install_beside):
            with self.subTest(name):
                self.assert_ok(done)
                self.assertTrue(os.path.exists(world.timer))
                self.assertEqual(sched.read_bytes(world.table), table)
                self.assertNotIn(["-"], world.calls("cron"))

    def test_a_complete_block_refuses_the_install(self):
        for name, table in {"one block": OLD_BLOCK, "two blocks": BROKEN["two blocks"]}.items():
            with self.subTest(name):
                world = self.with_table(self.world().add_scheduler("systemd"), table)

                done = world.run("install", "--scheduler", "systemd")

                self.assert_refused(world, done, world.before, "cron", "worklog uninstall")


class ReadingTest(CrontabCase):
    def test_no_crontab_for_the_user_is_an_empty_table_whatever_the_status_and_prefix(self):
        cases = {
            "plain": Outcome(1, "no crontab for demo\n"),
            "with a prefix and another status": Outcome(2, "crontab: no crontab for demo\n"),
            "an empty table": Outcome(0), "a table with a remark on stderr": Outcome(0, "crontab: a remark\n"),
        }

        def install_from(world, outcome):
            return world.add_scheduler("cron", {"-l": outcome}).run("install", "--scheduler", "cron")

        for name, world, _outcome, done in self.table(cases, install_from):
            with self.subTest(name):
                self.assert_ok(done)
                table = sched.read_bytes(world.table)
                self.assertEqual(len(sched.cron_block(table).splitlines()), 4)
                self.assertEqual(without_block(table), b"")
                reads = [call for call in world.calls("cron", with_locale=True) if call[1:] == ["-l"]]
                self.assertTrue(reads)
                self.assertEqual({call[0] for call in reads}, {"C"}, "LC_ALL of crontab -l")

    def test_any_other_failure_to_read_refuses_the_install_and_never_writes_a_table(self):
        def install_from(world, outcome):
            world.add_scheduler("cron", {"-l": outcome})
            world.before = world.snapshot()
            return world.run("install", "--scheduler", "cron")

        for name, world, _outcome, done in self.table(UNREADABLE, install_from):
            with self.subTest(name):
                self.assert_refused(world, done, world.before, "crontab")


if __name__ == "__main__":
    unittest.main()
