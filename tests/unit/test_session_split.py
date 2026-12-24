"""Which part of a session a report sees: the entries stamped in (start, end], and only when both the whole
session and that part are work. Read through `digest --json` with ranges, on small synthetic transcripts."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract_kit as kit  # noqa: E402
import scheduling_kit as sched  # noqa: E402
import session_kit as sessions  # noqa: E402
from session_kit import answered, said  # noqa: E402

AT = "2026-12-22T12:00:00"
CHANGED = "2026-12-22T11:00:00-05:00"
UNTIL_THE_CLOSE = ("--from", "2026-12-18T09:00", "--to", "2026-12-18T17:00")
AFTER_THE_CLOSE = ("--from", "2026-12-18T17:00", "--to", "2026-12-19T09:00")
MONDAY = ("--from", "2026-12-14", "--to", "2026-12-14")
TUESDAY = ("--from", "2026-12-15", "--to", "2026-12-15")
ON_MONDAY, ON_TUESDAY = "2026-12-14T10:00:00-05:00", "2026-12-15T10:00:00-05:00"
COMMIT = "[main 1a2b3c4] Add the cache"


def on_friday(clock):
    return "2026-12-18T%s-05:00" % clock


class SplitTest(sessions.SessionCase):
    def test_an_entry_at_the_start_belongs_before_it_and_an_entry_at_the_end_belongs_to_the_span(self):
        self.add_session("sess-split", said(on_friday("09:00:00"), "at the start"),
                         said(on_friday("09:00:01"), "just after the start"), said(on_friday("17:00:00"), "at the end"),
                         said(on_friday("17:00:01"), "just after the end"), changed=CHANGED)

        self.assertEqual(self.prompts(*UNTIL_THE_CLOSE, at=AT), {"sess-split": ["just after the start", "at the end"]})
        self.assertEqual(self.prompts(*AFTER_THE_CLOSE, at=AT), {"sess-split": ["just after the end"]})

    def test_an_entry_without_a_usable_timestamp_goes_with_the_one_before_it_and_the_first_ones_with_the_first(self):
        self.add_session("sess-unstamped", said(None, "opening"), said(on_friday("16:30:00"), "before"),
                         kit.user("unreadable stamp", timestamp="yesterday"), said(None, "follows before"),
                         said(on_friday("17:20:00"), "after"), said(None, "follows after"), changed=CHANGED)

        self.assertEqual(self.prompts(*UNTIL_THE_CLOSE, at=AT),
                         {"sess-unstamped": ["opening", "before", "unreadable stamp", "follows before"]})
        self.assertEqual(self.prompts(*AFTER_THE_CLOSE, at=AT), {"sess-unstamped": ["after", "follows after"]})

    def test_entries_out_of_time_order_are_each_placed_by_their_own_timestamp(self):
        self.add_session("sess-order", said(on_friday("17:20:00"), "after"), said(on_friday("16:00:00"), "before"),
                         said(None, "follows before"), said(on_friday("17:30:00"), "after again"), changed=CHANGED)

        self.assertEqual(self.prompts(*UNTIL_THE_CLOSE, at=AT), {"sess-order": ["before", "follows before"]})
        self.assertEqual(self.prompts(*AFTER_THE_CLOSE, at=AT), {"sess-order": ["after", "after again"]})

    def test_a_session_without_any_timestamp_is_placed_by_the_time_its_file_was_changed(self):
        self.add_session("sess-no-stamps", said(None, "Tidy the loader"), changed=on_friday("17:20:00"))

        self.assertEqual(self.prompts(*UNTIL_THE_CLOSE, at=AT), {})
        self.assertEqual(self.prompts(*AFTER_THE_CLOSE, at=AT), {"sess-no-stamps": ["Tidy the loader"]})

    def test_a_transcript_last_changed_before_the_start_is_not_read(self):
        self.add_session("sess-old", said(on_friday("17:20:00"), "Stamped later than the file"),
                         changed=on_friday("16:00:00"))
        self.add_session("sess-new", said(on_friday("17:20:00"), "Tidy the loader"), changed=CHANGED)

        self.assertEqual(self.prompts(*AFTER_THE_CLOSE, at=AT), {"sess-new": ["Tidy the loader"]})


class PartFactsTest(sessions.SessionCase):
    def test_a_part_has_the_facts_of_its_own_entries_and_the_directory_of_the_whole_session(self):
        address = "https://git.example.com/demo/pull/%d"
        self.add_session(
            "sess-facts",
            said(ON_MONDAY, kit.command_wrapper("goal", "Finish ABC-1")),
            answered(ON_MONDAY, [kit.text_block("See " + address % 1), kit.tool_use("Edit", {"file_path": "/a"})]),
            said(ON_TUESDAY, "Now ABC-2", cwd="/work/other", gitBranch=kit.ABSENT),
            said("2026-12-15T10:01:00-05:00", [kit.tool_result(COMMIT)], gitBranch=kit.ABSENT),
            answered("2026-12-15T10:02:00-05:00", "Done, see " + address % 2, gitBranch=kit.ABSENT),
            said("2026-12-16T10:00:00-05:00", "Then ABC-3", gitBranch="later"), changed=CHANGED)

        listed = self.digest(*TUESDAY, at=AT)["sessions"]

        self.assertEqual(len(listed), 1)
        wanted = {
            "session_id": "sess-facts", "project_dir": sessions.PROJECT, "cwd": kit.CWD, "repo": None,
            "branch": "later", "prompt_count": 1, "prompts": ["Now ABC-2"], "goal": None,
            "last_assistant_text": "Done, see " + address % 2, "jira_keys": ["ABC-2"], "mr_urls": [address % 2],
            "commits": ["Add the cache"], "files_edited": 0,
            "start": "2026-12-15T10:00:00.000-05:00", "end": "2026-12-15T10:02:00.000-05:00",
        }
        self.assertEqual({key: listed[0].get(key, "missing") for key in wanted}, wanted)

    def test_sessions_are_listed_by_the_end_of_their_part_and_then_by_id(self):
        later, last = "2026-12-14T11:00:00-05:00", "2026-12-15T09:00:00-05:00"
        self.add_session("c", said(ON_MONDAY, "Work"), said(last, "Work outside the range"), changed=CHANGED)
        self.add_session("b", said(later, "Work"), changed=CHANGED)
        self.add_session("a", said(later, "Work"), changed=CHANGED)

        listed = [session["session_id"] for session in self.digest(*MONDAY, at=AT)["sessions"]]

        self.assertEqual(listed, ["c", "a", "b"])


class WorkTest(sessions.SessionCase):
    """Each table entry ends on Tuesday, the day of the range. A session of plain work stands beside it."""

    def assert_listed(self, lines, is_listed):
        self.add_session("sess-control", said(ON_TUESDAY, "Plain work"), changed=CHANGED)
        self.add_session("sess-case", *lines, changed=CHANGED)
        wanted = {"sess-control", "sess-case"} if is_listed else {"sess-control"}
        self.assertEqual(set(self.prompts(*TUESDAY, at=AT)), wanted)

    def test_a_session_that_opened_as_a_report_is_left_out_though_its_part_in_the_span_is_work(self):
        self.assert_listed([said(ON_MONDAY, "/weekly-report"), said(ON_TUESDAY, "Tidy the loader"),
                            said(ON_TUESDAY, [kit.tool_result(COMMIT)])], False)

    def test_a_part_that_opens_as_a_report_is_left_out_unless_it_did_other_work(self):
        opening = [said(ON_MONDAY, "Tidy the loader"), said(ON_TUESDAY, "/weekly-report")]
        for more, is_listed in (([], False), ([said(ON_TUESDAY, [kit.tool_result(COMMIT)])], True)):
            with self.subTest(other_work=bool(more)):
                self.assert_listed(opening + more, is_listed)

    def test_a_part_without_a_prompt_counts_only_when_it_has_a_result(self):
        opening = [said(ON_MONDAY, "Tidy the loader"), answered(ON_TUESDAY, "Still tidying.")]
        edit = answered(ON_TUESDAY, [kit.tool_use("Edit", {"file_path": "/work/demo/a.py"})])
        for more, is_listed in (([], False), ([edit], True)):
            with self.subTest(result=bool(more)):
                self.assert_listed(opening + more, is_listed)

    def test_a_session_of_a_scratch_project_is_left_out(self):
        self.add_session("sess-control", said(ON_TUESDAY, "Plain work"), changed=CHANGED)
        self.add_session("sess-scratch", said(ON_TUESDAY, "Try something"), changed=CHANGED, project="-tmp-demo")

        self.assertEqual(set(self.prompts(*TUESDAY, at=AT)), {"sess-control"})

    @sched.needs_permissions
    def test_a_transcript_that_cannot_be_read_is_logged_and_the_others_are_reported(self):
        self.add_session("sess-control", said(ON_TUESDAY, "Plain work"), changed=CHANGED)
        os.chmod(self.add_session("sess-closed", said(ON_TUESDAY, "Work"), changed=CHANGED), 0)

        self.assertEqual(set(self.prompts(*TUESDAY, at=AT)), {"sess-control"})

        lines = self.log_lines()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("sess-closed", lines[0])


if __name__ == "__main__":
    unittest.main()
