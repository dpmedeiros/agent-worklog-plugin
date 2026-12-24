"""`/worklog:skip`: which transcript entries count as the command, and what it does.

The first half reads single entries through `Harness.entries`: a `skip` signal is the adapter's answer. Its text is not
looked at, because it carries no value, and neither is a `command` signal beside it.
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract_kit as kit  # noqa: E402
import session_kit as sessions  # noqa: E402
from session_kit import answered, said  # noqa: E402

FULL = "worklog:skip"
FLAGS = ("isMeta", "isCompactSummary", "isVisibleInTranscriptOnly")
WRAPPER = kit.command_wrapper(FULL, None)  # the shape that Claude Code 2.1.358 writes
NAME = "<command-name>/worklog:skip</command-name>"
NAME_FIRST = "<command-name>/%s</command-name>\n<command-message>%s</command-message>"
QUOTES = {
    "after other words": "What does this mean? " + WRAPPER,
    "on a later line": "From the log:\n" + WRAPPER,
    "in backticks": "`" + WRAPPER + "`",
    "in the arguments of another command": kit.command_wrapper("goal", "Explain " + WRAPPER),
    "after the tag of a wrapper without a name": "<command-message>demo</command-message>\nI pasted " + WRAPPER,
    "in arguments that come before the name of another command":
        "<command-message>goal</command-message>\n<command-args>Explain %s</command-args>\n"
        "<command-name>/goal</command-name>" % NAME,
    "in the arguments of a wrapper without a name":
        "<command-message>demo</command-message>\n<command-args>%s</command-args>" % NAME,
    "in the message of another command":
        "<command-message>%s</command-message>\n<command-name>/goal</command-name>" % NAME,
    "in the output of a local command": "<local-command-stdout>%s</local-command-stdout>" % WRAPPER,
}
OTHER_COMMANDS = (
    "skip", "worklog:skipper", "worklog:skip-all", "worklog:skip:more", "worklog:report", "other:skip",
    "worklog-old:skip", "my-worklog:skip", "x:worklog:skip", "skipper", "no-skip", "worklog",
)
AT = "2026-12-22T12:00:00"
RANGE = ("--from", "2026-12-14", "--to", "2026-12-16")
MONDAY, TUESDAY = "2026-12-14T10:00:00-05:00", "2026-12-15T10:00:00-05:00"
FRIDAY, SUNDAY = "2026-12-18T10:00:00-05:00", "2026-12-20T10:00:00-05:00"

# What `/compact` leaves at the end of a transcript, and what a fork made after it starts with. The summary quotes the
# earlier work and the skip command.
COMPACTED = (
    dict(kit.make_entry("system", subtype="compact_boundary", isMeta=False, timestamp=sessions.stamp(MONDAY)),
         content="Conversation compacted", parentUuid=None, compactMetadata={"trigger": "manual"}),
    said(MONDAY, "This session is being continued from a previous conversation that ran out of context. The summary "
                 "below covers the earlier portion of the conversation.\n\nSummary:\nAll user messages:\n"
                 "Tidy the loader\n" + WRAPPER + "\n\nRead the full transcript at: /work/sess-original.jsonl",
         isVisibleInTranscriptOnly=True, isCompactSummary=True),
    said(MONDAY, "<local-command-caveat>The command below was run directly.</local-command-caveat>", isMeta=True),
    said(MONDAY, "<command-name>/compact</command-name>\n            <command-message>compact</command-message>\n"
                 "            <command-args></command-args>"),
    said(MONDAY, "<local-command-stdout>Compacted (ctrl+o to see full summary)</local-command-stdout>"),
)
FORK_WORK = (said(TUESDAY, "Write the index"), answered(TUESDAY, "Written."))


class SkipSignalTest(kit.ContractCase):
    def kinds(self, line):
        return [kind for kind, _text in self.signals_of(line)]

    def test_a_user_text_that_begins_with_the_command_wrapper_gives_one_skip_signal(self):
        contents = {
            "message tag first, no arguments": WRAPPER, "empty arguments": kit.command_wrapper(FULL),
            "name tag first": NAME_FIRST % (FULL, FULL), "arguments": kit.command_wrapper(FULL, "please"),
            "white space around it": "\n  " + WRAPPER + "\n",
            "another name in the arguments": kit.command_wrapper(FULL, "<command-name>/goal</command-name>"),
            "arguments before the name": "<command-message>%s</command-message>\n<command-args></command-args>\n"
                                         "<command-name>/%s</command-name>" % (FULL, FULL),
            "a text block": [kit.text_block(WRAPPER)],
            "a text block after another": [kit.text_block("Tidy the loader"), kit.text_block(WRAPPER)],
        }
        for form, content in contents.items():
            with self.subTest(form):
                self.assertEqual(self.kinds(kit.user(content)).count("skip"), 1)

    def test_a_flagged_wrapper_gives_a_skip_signal_and_nothing_else_that_a_prompt_or_command_gives(self):
        for flag in FLAGS:
            for wrapper in (WRAPPER, kit.command_wrapper(FULL)):
                with self.subTest(flag=flag, wrapper=wrapper):
                    self.assertEqual(self.kinds(kit.user(wrapper, **{flag: True})), ["skip"])

    def test_a_wrapper_quoted_or_pasted_later_in_a_prompt_gives_no_skip_signal(self):
        for place, text in QUOTES.items():
            for flags in ({}, {"isMeta": True}):
                with self.subTest(place=place, flags=flags):
                    self.assertNotIn("skip", self.kinds(kit.user(text, **flags)))

    def test_a_wrapper_in_a_tool_result_or_in_assistant_text_gives_no_skip_signal(self):
        lines = {
            "tool result": kit.user([kit.tool_result(WRAPPER)]),
            "tool result of text blocks": kit.user([kit.tool_result([kit.text_block(WRAPPER)])]),
            "flagged tool result": kit.user([kit.tool_result(WRAPPER)], isMeta=True),
            "assistant string": kit.assistant(WRAPPER),
            "assistant text block": kit.assistant([kit.text_block(WRAPPER)]),
            "an entry that is neither": kit.make_entry("system", WRAPPER),
        }
        for place, line in lines.items():
            with self.subTest(place):
                self.assertNotIn("skip", self.kinds(line))

    def test_a_wrapper_in_a_sidechain_gives_no_entry(self):
        self.assertEqual(self.read_entries(kit.user(WRAPPER, isSidechain=True)), [])

    def test_another_command_or_the_command_typed_as_plain_text_gives_no_skip_signal(self):
        texts = [kit.command_wrapper(name, args) for name in OTHER_COMMANDS for args in (None, "")]
        for text in texts + ["/worklog:skip", "/skip", "skip"]:
            for flags in ({}, *({flag: True} for flag in FLAGS)):
                with self.subTest(text, flags=flags):
                    self.assertNotIn("skip", self.kinds(kit.user(text, **flags)))


class SkippedSessionTest(sessions.SessionCase):
    def add_work(self, session_id, *more, project=sessions.PROJECT):
        self.add_session(session_id, said(MONDAY, "Tidy the loader"), answered(MONDAY, "Tidy."), *more,
                         changed=SUNDAY, project=project)

    def test_a_skipped_session_is_left_out_whole_wherever_the_command_stands(self):
        self.add_work("sess-kept")
        self.add_work("sess-in-the-range", said(TUESDAY, WRAPPER), said(TUESDAY, "More work"))
        self.add_work("sess-after-the-range", said(FRIDAY, WRAPPER))
        self.add_work("sess-with-arguments", said(FRIDAY, kit.command_wrapper(FULL, "please")))
        self.add_work("sess-flagged", said(FRIDAY, WRAPPER, isMeta=True))
        self.add_session("sess-before-the-range", said("2026-12-11T09:00:00-05:00", WRAPPER),
                         said(MONDAY, "Tidy the loader"), changed=SUNDAY)

        document = self.digest(*RANGE, at=AT)

        self.assertEqual([session["session_id"] for session in document["sessions"]], ["sess-kept"])
        self.assertEqual(document["skipped_sessions"], 5)

    def test_a_session_with_the_skip_command_of_another_plugin_or_of_the_user_is_reported(self):
        others = {"sess-other-plugin": said(TUESDAY, kit.command_wrapper("other:skip", None)),
                  "sess-user": said(TUESDAY, kit.command_wrapper("skip", None)),
                  "sess-user-arguments": said(TUESDAY, kit.command_wrapper("skip", "a test")),
                  "sess-user-flagged": said(TUESDAY, kit.command_wrapper("skip", None), isMeta=True)}
        for session_id, command in others.items():
            self.add_work(session_id, command)

        document = self.digest(*RANGE, at=AT)

        self.assertEqual({session["session_id"] for session in document["sessions"]}, set(others))
        self.assertEqual(document["skipped_sessions"], 0)
        self.assertEqual(self.log_lines(), [])

    def test_a_fork_made_after_compact_is_reported_with_its_new_work_only(self):
        self.add_work("sess-original", said(MONDAY, WRAPPER), *COMPACTED)
        self.add_session("sess-fork", *COMPACTED, *FORK_WORK, changed=SUNDAY)

        document = self.digest(*RANGE, at=AT)
        text = self.run_well("digest", *RANGE, at=AT).stdout.decode("utf-8")

        self.assertEqual({session["session_id"]: session["prompts"] for session in document["sessions"]},
                         {"sess-fork": ["Write the index"]})
        self.assertEqual(document["skipped_sessions"], 1)
        self.assertIn("Write the index", text)
        for output in (json.dumps(document), text):
            self.assertNotRegex(output, "(?i)loader|earlier portion|sess-original|worklog:skip")

    def test_the_command_typed_in_a_fork_made_after_compact_leaves_the_fork_out(self):
        self.add_session("sess-fork", *COMPACTED, *FORK_WORK, said(FRIDAY, WRAPPER), changed=SUNDAY)

        document = self.digest(*RANGE, at=AT)

        self.assertEqual((document["sessions"], document["skipped_sessions"]), ([], 1))

    def test_a_session_that_only_quotes_the_command_is_reported(self):
        self.add_work("sess-quote", said(TUESDAY, QUOTES["on a later line"]), answered(TUESDAY, WRAPPER),
                      said(TUESDAY, [kit.tool_result(WRAPPER)]))

        document = self.digest(*RANGE, at=AT)

        self.assertEqual([session["session_id"] for session in document["sessions"]], ["sess-quote"])
        self.assertEqual(document["skipped_sessions"], 0)

    def test_only_a_skipped_session_with_entries_in_the_span_is_counted_and_logged_with_its_id_and_project(self):
        self.add_work("sess-skipped", said(FRIDAY, WRAPPER), project="-work-private")
        self.add_session("sess-elsewhere", said(FRIDAY, "Other work"), said(FRIDAY, WRAPPER), changed=SUNDAY)

        document = self.digest(*RANGE, at=AT)

        self.assertEqual((document["sessions"], document["skipped_sessions"]), ([], 1))
        lines = self.log_lines()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("sess-skipped", lines[0])
        self.assertIn("-work-private", lines[0])

    def test_a_skipped_session_of_a_scratch_project_is_neither_counted_nor_logged(self):
        self.add_work("sess-scratch", said(TUESDAY, WRAPPER), project="-tmp-demo")

        self.assertEqual(self.digest(*RANGE, at=AT)["skipped_sessions"], 0)
        self.assertEqual(self.log_lines(), [])

    def test_the_text_digest_and_stderr_do_not_mention_a_skipped_session(self):
        self.add_work("sess-kept")
        self.add_work("sess-skipped", said(FRIDAY, WRAPPER), project="-work-private")

        done = self.run_well("digest", *RANGE, at=AT)

        self.assertIn(b"Tidy the loader", done.stdout)
        self.assertNotRegex(done.stdout + done.stderr, b"(?i)skip|-work-private")
        self.assertEqual(len(self.log_lines()), 1, self.log_lines())

    def test_a_scheduled_report_leaves_a_skipped_session_out_and_logs_it(self):
        self.add_work("sess-skipped", said(SUNDAY, WRAPPER), project="-work-private")

        self.run_well("weekly", at=AT)

        self.assertEqual(self.model.calls(), [])
        self.assertIn("No work sessions", self.report_text("2026-12-18.md"))
        self.assertNotRegex(self.report_text("2026-12-18.md"), "(?i)skip|-work-private")
        lines = [line for line in self.log_lines() if "sess-skipped" in line]
        self.assertEqual(len(lines), 1, self.log_lines())
        self.assertIn("-work-private", lines[0])


if __name__ == "__main__":
    unittest.main()
