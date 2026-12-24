"""The Claude adapter's transcript reader: `Harness.entries(stream)`.

The adapter turns each transcript line into a neutral entry and decides nothing else. These tests pin what it emits:
which lines it drops, the stamp, cwd and branch of each entry, and the ordered signals for assistant and user entries.
What the core does with the signals (stripping assistant text, cutting prompts and goals, windows, `kind`) is not
tested here.

Expected values are literals, not computed from the code under test.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract_kit as kit  # noqa: E402

LATER = "2026-12-14T10:01:00.000Z"

# Names that resemble the plugin-qualified report command `<ns>:weekly-report` and must stay ordinary work.
QUALIFIED_LOOKALIKES = (
    "x:weekly-reporter", "x:weekly-report-extra", "x:weekly-report_2", "x:weekly-report:more", "x:my-weekly-report",
    ":weekly-report", "a:b:weekly-report", "x::weekly-report", "x/weekly-report", "x+y:weekly-report",
    kit.E_ACUTE + ":weekly-report",
)


class LineParsingTest(kit.ContractCase):
    def test_lines_that_are_not_json_objects_are_skipped_and_the_rest_are_read_in_order(self):
        entries = self.read_entries(
            kit.user("first"),
            b"this is not json",
            b"\xff\xfe not utf-8 \x80",
            b"",
            b'["a", "list"]',
            b'"a string"',
            b"42",
            b"null",
            b"true",
            kit.user("second", timestamp=LATER),
        )

        self.assertEqual([entry.stamp for entry in entries], [kit.STAMP, LATER])

    def test_a_truncated_last_line_is_skipped_and_the_earlier_entries_are_kept(self):
        truncated = b'{"type": "user", "timestamp": "2026-12-14T10:02:00.000Z", "message": {"role": "us'

        entries = self.read_entries(kit.user("first"), truncated, final_newline=False)

        self.assertEqual([entry.stamp for entry in entries], [kit.STAMP])

    def test_an_empty_stream_gives_no_entries(self):
        self.assertEqual(self.read_entries(), [])

    def test_a_file_opened_for_binary_reading_is_a_valid_stream(self):
        path = os.path.join(self.root, "projects", "-work-demo", "sess-1.jsonl")
        kit.write_text(path, '{"type": "user", "timestamp": "%s", "message": {"role": "user", "content": "hi"}}\n'
                       % kit.STAMP)

        with open(path, "rb") as stream:
            entries = list(self.claude().entries(stream))

        self.assertEqual(kit.summary(entries), [(kit.STAMP, None, None, [("prompt", "hi")])])


class EntryFieldsTest(kit.ContractCase):
    def test_the_stamp_cwd_and_branch_of_an_entry_are_its_timestamp_cwd_and_git_branch(self):
        entry = self.only_entry(kit.user("hi", timestamp=LATER, cwd="/work/other", gitBranch="feature/demo"))

        self.assertEqual((entry.stamp, entry.cwd, entry.branch), (LATER, "/work/other", "feature/demo"))

    def test_a_timestamp_string_is_passed_on_as_text_whether_or_not_it_can_be_used(self):
        for text in ("not a timestamp", "9999-12-31T23:59:59.999Z", "0001-01-01T00:00:00Z", "2026-12-14"):
            with self.subTest(timestamp=text):
                self.assertEqual(self.only_entry(kit.user("hi", timestamp=text)).stamp, text)

    def test_a_timestamp_that_is_not_a_string_gives_no_stamp_and_the_entry_is_kept(self):
        for value in (None, 1765706400, ["2026-12-14T10:00:00Z"], {"at": "2026-12-14T10:00:00Z"}, kit.ABSENT):
            with self.subTest(timestamp=value):
                entry = self.only_entry(kit.user("hi", timestamp=value))

                self.assertIsNone(entry.stamp)
                self.assertEqual([signal.kind for signal in entry.signals], ["prompt"])

    def test_a_cwd_or_branch_that_is_empty_or_not_a_string_is_none(self):
        for value in ("", None, 7, ["x"], kit.ABSENT):
            with self.subTest(value=value):
                entry = self.only_entry(kit.user("hi", cwd=value, gitBranch=value))

                self.assertIsNone(entry.cwd)
                self.assertIsNone(entry.branch)

    def test_each_entry_reports_only_its_own_cwd_and_branch(self):
        entries = self.read_entries(
            kit.user("one", cwd="/work/one", gitBranch="topic"),
            kit.user("two", cwd=kit.ABSENT, gitBranch=kit.ABSENT),
        )

        self.assertEqual([(e.cwd, e.branch) for e in entries], [("/work/one", "topic"), (None, None)])

    def test_entries_come_in_transcript_order(self):
        stamps = ["2026-12-14T10:0%d:00.000Z" % minute for minute in (3, 1, 2)]

        entries = self.read_entries(*[kit.user("m", timestamp=stamp) for stamp in stamps])

        self.assertEqual([entry.stamp for entry in entries], stamps)

    def test_an_entry_without_signals_is_still_yielded_with_its_stamp_cwd_and_branch(self):
        entry = self.only_entry(kit.make_entry("attachment", timestamp=LATER))

        self.assertEqual((entry.stamp, entry.cwd, entry.branch, entry.signals), (LATER, kit.CWD, kit.BRANCH, ()))

    def test_an_entry_whose_message_is_not_an_object_gives_no_signals_but_keeps_its_place(self):
        for message in ("a string", ["a", "list"], None, 5):
            with self.subTest(message=message):
                for kind in ("user", "assistant"):
                    entry = self.only_entry(kit.make_entry(kind, message=message, timestamp=LATER))

                    self.assertEqual((entry.stamp, entry.cwd, entry.branch, entry.signals),
                                     (LATER, kit.CWD, kit.BRANCH, ()))

    def test_entries_that_are_neither_user_nor_assistant_give_no_signals(self):
        for kind in ("system", "summary", "attachment", "file-history-snapshot"):
            with self.subTest(type=kind):
                entry = self.only_entry(kit.make_entry(kind, "text that must not count"))

                self.assertEqual(entry.signals, ())


class SidechainTest(kit.ContractCase):
    def test_a_sidechain_entry_gives_no_entry_at_all(self):
        entries = self.read_entries(
            kit.user("main prompt", timestamp="2026-12-14T10:00:00.000Z"),
            kit.user("side prompt", timestamp="2026-12-14T10:01:00.000Z", cwd="/work/side", gitBranch="side",
                     isSidechain=True),
            kit.assistant([kit.text_block("side answer"), kit.tool_use("Edit", {"file_path": "/work/side/x.py"})],
                          timestamp="2026-12-14T10:02:00.000Z", isSidechain=True),
            kit.make_entry("attachment", timestamp="2026-12-14T10:03:00.000Z", isSidechain=True),
            kit.user("main again", timestamp="2026-12-14T10:04:00.000Z"),
        )

        self.assertEqual(kit.summary(entries), [
            ("2026-12-14T10:00:00.000Z", kit.CWD, kit.BRANCH, [("prompt", "main prompt")]),
            ("2026-12-14T10:04:00.000Z", kit.CWD, kit.BRANCH, [("prompt", "main again")]),
        ])

    def test_an_entry_marked_false_or_null_or_unmarked_is_a_main_conversation_entry(self):
        for value in (False, None, kit.ABSENT):
            with self.subTest(isSidechain=value):
                self.assertEqual(self.signals_of(kit.user("hello", isSidechain=value)), [("prompt", "hello")])


class FlaggedUserEntryTest(kit.ContractCase):
    """Compaction summaries and meta entries are not prompts, but they still carry stamps."""

    FLAGS = ("isMeta", "isCompactSummary", "isVisibleInTranscriptOnly")

    def test_a_flagged_user_entry_gives_no_signals_but_keeps_its_stamp_cwd_and_branch(self):
        for flag in self.FLAGS:
            with self.subTest(flag=flag):
                line = kit.user("This session is being continued from an earlier one. Summary: ...",
                                timestamp=LATER, cwd="/work/other", gitBranch="topic", **{flag: True})

                entry = self.only_entry(line)

                self.assertEqual((entry.stamp, entry.cwd, entry.branch, entry.signals),
                                 (LATER, "/work/other", "topic", ()))

    def test_the_shape_seen_in_real_compaction_summaries_gives_no_signals(self):
        line = kit.user("This session is being continued from an earlier one.", isMeta=None, isCompactSummary=True,
                        isVisibleInTranscriptOnly=True)

        self.assertEqual(self.only_entry(line).signals, ())

    def test_flagged_entries_give_no_command_and_no_tool_output_either(self):
        for flag in self.FLAGS:
            with self.subTest(flag=flag):
                command = kit.user(kit.command_wrapper("goal", "Ship it"), **{flag: True})
                output = kit.user([kit.tool_result("[main 1a2b3c4] Add the cache")], **{flag: True})

                self.assertEqual(self.only_entry(command).signals, ())
                self.assertEqual(self.only_entry(output).signals, ())

    def test_a_flag_that_is_false_or_null_leaves_the_entry_an_ordinary_one(self):
        for flag in self.FLAGS:
            for value in (False, None):
                with self.subTest(flag=flag, value=value):
                    self.assertEqual(self.signals_of(kit.user("Real prompt", **{flag: value})),
                                     [("prompt", "Real prompt")])

    def test_the_flags_do_not_apply_to_assistant_entries(self):
        for flag in self.FLAGS:
            with self.subTest(flag=flag):
                self.assertEqual(self.signals_of(kit.assistant("Answer", **{flag: True})),
                                 [("assistant_text", "Answer")])


class AssistantSignalsTest(kit.ContractCase):
    def test_string_content_is_one_text_block(self):
        self.assertEqual(self.signals_of(kit.assistant("Fixed the loader.")), [("assistant_text", "Fixed the loader.")])

    def test_each_text_block_gives_assistant_text_in_order(self):
        line = kit.assistant([kit.text_block("First."), kit.text_block("Second.")])

        self.assertEqual(self.signals_of(line), [("assistant_text", "First."), ("assistant_text", "Second.")])

    def test_blocks_of_other_types_and_stray_items_give_nothing(self):
        line = kit.assistant([
            {"type": "thinking", "thinking": "hmm"}, "stray string", 5, None, {"type": "image"},
            kit.text_block("Visible."),
        ])

        self.assertEqual(self.signals_of(line), [("assistant_text", "Visible.")])

    def test_content_that_is_neither_a_string_nor_a_list_gives_no_signals(self):
        for content in (None, 7, {"type": "text", "text": "x"}, []):
            with self.subTest(content=content):
                self.assertEqual(self.signals_of(kit.assistant(content)), [])

    def test_signals_follow_the_order_of_the_blocks(self):
        line = kit.assistant([
            kit.text_block("Starting."),
            kit.tool_use("Write", {"file_path": "/work/demo/a.py"}),
            kit.tool_use("Bash", {"command": "ls"}),
            kit.text_block("Done."),
        ])

        self.assertEqual(self.signals_of(line), [
            ("assistant_text", "Starting."), ("file_edit", "/work/demo/a.py"), ("shell_command", "ls"),
            ("assistant_text", "Done."),
        ])


class EditToolTest(kit.ContractCase):
    def test_each_edit_tool_with_a_file_path_gives_file_edit(self):
        for name in ("Edit", "MultiEdit", "Write"):
            with self.subTest(tool=name):
                line = kit.assistant([kit.tool_use(name, {"file_path": "/work/demo/a.py"})])

                self.assertEqual(self.signals_of(line), [("file_edit", "/work/demo/a.py")])

    def test_a_notebook_edit_names_its_notebook_path(self):
        line = kit.assistant([kit.tool_use("NotebookEdit", {"notebook_path": "/work/demo/n.ipynb"})])

        self.assertEqual(self.signals_of(line), [("file_edit", "/work/demo/n.ipynb")])

    def test_an_edit_tool_without_a_usable_path_gives_nothing(self):
        for tool_input in ({}, {"file_path": ""}, {"file_path": None}, {"file_path": 7}, {"other": "/work/demo/a.py"}):
            with self.subTest(tool_input=tool_input):
                self.assertEqual(self.signals_of(kit.assistant([kit.tool_use("Edit", tool_input)])), [])

    def test_a_tool_that_only_reads_gives_nothing_even_with_a_file_path(self):
        for name in ("Read", "Grep", "Glob", "mcp__demo__lookup"):
            with self.subTest(tool=name):
                line = kit.assistant([kit.tool_use(name, {"file_path": "/work/demo/a.py"})])

                self.assertEqual(self.signals_of(line), [])

    def test_a_tool_use_block_without_a_name_gives_nothing(self):
        line = kit.assistant([{"type": "tool_use", "id": "toolu_0002", "input": {"file_path": "/work/demo/a.py"}}])

        self.assertEqual(self.signals_of(line), [])


class SubagentAndSkillTest(kit.ContractCase):
    def test_agent_and_task_calls_give_subagent_without_text(self):
        for name in ("Agent", "Task"):
            for tool_input in ({"prompt": "look at the loader"}, {}):
                with self.subTest(tool=name, tool_input=tool_input):
                    self.assertEqual(self.signals_of(kit.assistant([kit.tool_use(name, tool_input)])),
                                     [("subagent", None)])

    def test_the_report_skill_gives_report_tool_plain_or_qualified_by_a_plugin_name(self):
        for skill in ("weekly-report", "demo-plugin:weekly-report", "a:b:weekly-report"):
            with self.subTest(skill=skill):
                self.assertEqual(self.signals_of(kit.assistant([kit.tool_use("Skill", {"skill": skill})])),
                                 [("report_tool", None)])

    def test_a_skill_with_another_name_or_a_lookalike_gives_nothing(self):
        lookalikes = (
            "review", "weekly-report-v2", "myweekly-report", "my-weekly-report", "weekly-reports",
            "demo-plugin:weekly-report-extra", "demo-plugin:my-weekly-report", "", None, 7,
        )
        for skill in lookalikes:
            with self.subTest(skill=skill):
                self.assertEqual(self.signals_of(kit.assistant([kit.tool_use("Skill", {"skill": skill})])), [])


class ShellCommandTest(kit.ContractCase):
    def test_every_bash_command_gives_shell_command_because_the_core_applies_the_report_pattern(self):
        commands = (
            "ls -la",
            "worklog digest --week last --json",
            "worklog save --draft --week 2026-12-18 <<'EOF'\n- A bullet\nEOF",
            '"/opt/demo/bin/worklog" save --draft',
        )
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(self.signals_of(kit.assistant([kit.tool_use("Bash", {"command": command})])),
                                 [("shell_command", command)])


class NonObjectToolInputTest(kit.ContractCase):
    def test_a_tool_use_whose_input_is_not_an_object_gives_nothing_whatever_its_name(self):
        names = ("Edit", "MultiEdit", "Write", "NotebookEdit", "Agent", "Task", "Skill", "Bash")
        inputs = (None, "weekly-report", ["weekly-report"], 5, True)
        for name in names:
            for tool_input in inputs:
                with self.subTest(tool=name, tool_input=tool_input):
                    self.assertEqual(self.signals_of(kit.assistant([kit.tool_use(name, tool_input)])), [])

    def test_a_tool_use_with_a_missing_input_gives_nothing(self):
        line = kit.assistant([{"type": "tool_use", "id": "toolu_0003", "name": "Agent"}])

        self.assertEqual(self.signals_of(line), [])


class UserPromptTest(kit.ContractCase):
    def test_a_string_message_is_one_prompt(self):
        self.assertEqual(self.signals_of(kit.user("Tidy the loader")), [("prompt", "Tidy the loader")])

    def test_the_prompt_text_is_stripped_before_it_is_classified_and_emitted(self):
        self.assertEqual(self.signals_of(kit.user("  \n Tidy the loader \t\n")), [("prompt", "Tidy the loader")])

    def test_the_adapter_does_not_cut_a_prompt_because_the_core_keeps_300_characters(self):
        text = "word " * 100 + "end"

        self.assertEqual(self.signals_of(kit.user(text)), [("prompt", text)])

    def test_each_text_block_is_classified_on_its_own_in_order(self):
        line = kit.user([kit.text_block("First request"), kit.text_block("Second request")])

        self.assertEqual(self.signals_of(line), [("prompt", "First request"), ("prompt", "Second request")])

    def test_empty_whitespace_or_non_string_text_gives_nothing(self):
        for content in ("", "   \n\t", [kit.text_block("")], [kit.text_block("  ")], [{"type": "text", "text": 5}],
                        [{"type": "text"}], None, 7):
            with self.subTest(content=content):
                self.assertEqual(self.signals_of(kit.user(content)), [])

    def test_blocks_that_are_not_text_or_tool_results_give_nothing(self):
        line = kit.user([{"type": "image", "source": {"type": "base64", "data": "AAAA"}}, "stray", 5, None])

        self.assertEqual(self.signals_of(line), [])

    def test_text_that_looks_like_a_tag_but_is_not_a_wrapper_is_a_prompt(self):
        texts = ("<b>bold</b> is the word I meant", '<div class="x">layout question', "see the <system-reminder> note")
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(self.signals_of(kit.user(text)), [("prompt", text)])


class WrapperNoiseTest(kit.ContractCase):
    def test_text_injected_by_the_harness_is_not_a_prompt(self):
        texts = (
            "<system-reminder>The task tools have not been used recently.</system-reminder>",
            "<local-command-stdout>Set model to the smaller one</local-command-stdout>",
            "<local-command-caveat>Caveat: the messages below were generated locally.</local-command-caveat>",
            "<user-prompt-submit-hook>extra context</user-prompt-submit-hook>",
            "<some_tag>underscore form</some_tag>",
            "[Request interrupted by user]",
            "[Request interrupted by user for tool use]",
        )
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(self.signals_of(kit.user(text)), [])

    def test_noise_inside_a_list_of_blocks_is_dropped_and_a_real_prompt_beside_it_is_kept(self):
        line = kit.user([
            kit.text_block("<system-reminder>Remember the rules.</system-reminder>"),
            kit.text_block("Please tidy the loader"),
        ])

        self.assertEqual(self.signals_of(line), [("prompt", "Please tidy the loader")])


class CommandWrapperTest(kit.ContractCase):
    """The command check runs before the noise check: the wrapper's own tags match the noise pattern."""

    def test_a_command_wrapper_gives_the_command_name_and_is_not_dropped_as_noise(self):
        self.assertEqual(self.signals_of(kit.user(kit.command_wrapper("model", "smaller"))), [("command", "model")])

    def test_the_arguments_of_a_command_other_than_goal_are_not_a_prompt(self):
        line = kit.user(kit.command_wrapper("compact", "keep the plan"))

        self.assertEqual(self.signals_of(line), [("command", "compact")])

    def test_a_wrapper_that_starts_with_the_name_tag_is_read_too(self):
        text = ("<command-name>/clear</command-name>\n<command-message>clear</command-message>\n"
                "<command-args></command-args>")

        self.assertEqual(self.signals_of(kit.user(text)), [("command", "clear")])

    def test_a_wrapper_inside_a_text_block_is_read_the_same_way(self):
        line = kit.user([kit.text_block(kit.command_wrapper("model", "smaller"))])

        self.assertEqual(self.signals_of(line), [("command", "model")])

    def test_a_goal_command_gives_the_command_then_the_goal_text(self):
        line = kit.user(kit.command_wrapper("goal", "Ship the retry rewrite"))

        self.assertEqual(self.signals_of(line), [("command", "goal"), ("goal", "Ship the retry rewrite")])

    def test_the_goal_text_is_not_cut_by_the_adapter_because_the_core_keeps_400_characters(self):
        text = "goal " * 90 + "end"

        line = kit.user(kit.command_wrapper("goal", text))

        self.assertEqual(self.signals_of(line), [("command", "goal"), ("goal", text)])

    def test_a_goal_command_without_arguments_or_with_blank_ones_gives_only_the_command(self):
        for args in ("", "   ", "\n \t\n"):
            with self.subTest(args=args):
                self.assertEqual(self.signals_of(kit.user(kit.command_wrapper("goal", args))), [("command", "goal")])

    def test_the_report_command_gives_the_command_then_report_request(self):
        for args in ("", "last"):
            with self.subTest(args=args):
                self.assertEqual(self.signals_of(kit.user(kit.command_wrapper("weekly-report", args))),
                                 [("command", "weekly-report"), ("report_request", None)])

    def test_a_command_whose_name_only_resembles_the_report_command_is_just_a_command(self):
        for name in ("weekly-reports", "my-weekly-report", "weekly-report-v2"):
            with self.subTest(name=name):
                self.assertEqual(self.signals_of(kit.user(kit.command_wrapper(name))), [("command", name)])

    def test_a_plugin_qualified_report_command_gives_its_full_name_then_report_request(self):
        for name in ("worklog:weekly-report", "My.plug_in-2:weekly-report"):
            for slash in ("/", ""):
                with self.subTest(name=name, slash=slash):
                    line = kit.user("<command-name>%s%s</command-name>\n<command-args>last</command-args>"
                                    % (slash, name))

                    self.assertEqual(self.signals_of(line), [("command", name), ("report_request", None)])

    def test_a_lookalike_of_the_plugin_qualified_report_command_is_just_a_command(self):
        for name in QUALIFIED_LOOKALIKES:
            with self.subTest(name=name):
                self.assertEqual(self.signals_of(kit.user(kit.command_wrapper(name))), [("command", name)])

    def test_a_goal_whose_text_opens_with_the_report_command_gives_report_request_before_the_goal(self):
        line = kit.user(kit.command_wrapper("goal", "/weekly-report last"))

        self.assertEqual(self.signals_of(line), [("command", "goal"), ("report_request", None),
                                                 ("goal", "/weekly-report last")])


class RawGoalTest(kit.ContractCase):
    def test_a_typed_goal_gives_the_command_then_the_goal_text(self):
        self.assertEqual(self.signals_of(kit.user("/goal Ship the cache rewrite")),
                         [("command", "goal"), ("goal", "Ship the cache rewrite")])

    def test_a_typed_goal_may_span_several_lines(self):
        self.assertEqual(self.signals_of(kit.user("/goal Ship the cache\nand the loader")),
                         [("command", "goal"), ("goal", "Ship the cache\nand the loader")])

    def test_a_bare_goal_gives_only_the_command(self):
        for text in ("/goal", "/goal   ", "  /goal \n"):
            with self.subTest(text=text):
                self.assertEqual(self.signals_of(kit.user(text)), [("command", "goal")])

    def test_a_word_that_only_starts_with_goal_is_an_ordinary_prompt(self):
        for text in ("/goals are for later", "/goalpost moved", "goal /goal later"):
            with self.subTest(text=text):
                self.assertEqual(self.signals_of(kit.user(text)), [("prompt", text)])

    def test_a_typed_goal_that_opens_with_the_report_command_gives_report_request_before_the_goal(self):
        self.assertEqual(self.signals_of(kit.user("/goal /weekly-report last")),
                         [("command", "goal"), ("report_request", None), ("goal", "/weekly-report last")])

    def test_a_goal_that_opens_with_the_plugin_qualified_report_command_gives_report_request_before_the_goal(self):
        goal = "/worklog:weekly-report last"
        for form, text in (("typed", "/goal " + goal), ("wrapper", kit.command_wrapper("goal", goal))):
            with self.subTest(form=form):
                self.assertEqual(self.signals_of(kit.user(text)),
                                 [("command", "goal"), ("report_request", None), ("goal", goal)])


class ReportRequestTest(kit.ContractCase):
    def test_a_typed_report_command_gives_report_request_before_the_prompt(self):
        for text in ("/weekly-report", "/weekly-report last", "/weekly-report 2026-12-18"):
            with self.subTest(text=text):
                self.assertEqual(self.signals_of(kit.user(text)), [("report_request", None), ("prompt", text)])

    def test_a_typed_plugin_qualified_report_command_gives_report_request_before_the_prompt(self):
        texts = (
            "/worklog:weekly-report", "/worklog:weekly-report last", "/worklog:weekly-report\nlast",
            "/worklog:weekly-report.", "/My.plug_in-2:weekly-report",
        )
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(self.signals_of(kit.user(text)), [("report_request", None), ("prompt", text)])

    def test_a_typed_lookalike_of_the_plugin_qualified_report_command_is_only_a_prompt(self):
        for name in QUALIFIED_LOOKALIKES:
            with self.subTest(name=name):
                text = "/%s last" % name

                self.assertEqual(self.signals_of(kit.user(text)), [("prompt", text)])

    def test_a_non_ascii_letter_right_after_the_typed_qualified_name_leaves_only_a_prompt(self):
        text = "/x:weekly-report" + kit.E_ACUTE

        self.assertEqual(self.signals_of(kit.user(text)), [("prompt", text)])

    def test_an_unqualified_report_command_still_matches_by_its_opening_characters_alone(self):
        text = "/weekly-reporter"

        self.assertEqual(self.signals_of(kit.user(text)), [("report_request", None), ("prompt", text)])

    def test_the_report_command_in_the_middle_of_a_prompt_is_only_a_prompt(self):
        for text in ("please run /weekly-report for me", "please run /worklog:weekly-report for me"):
            with self.subTest(text=text):
                self.assertEqual(self.signals_of(kit.user(text)), [("prompt", text)])

    def test_the_job_marker_is_left_to_the_core_so_a_marked_prompt_is_only_a_prompt(self):
        text = "[worklog-report-job]\nYou are running non-interactively as a scheduled job."

        self.assertEqual(self.signals_of(kit.user(text)), [("prompt", text)])

    def test_a_report_command_typed_as_a_text_block_is_the_same(self):
        line = kit.user([kit.text_block("/weekly-report")])

        self.assertEqual(self.signals_of(line), [("report_request", None), ("prompt", "/weekly-report")])


class ToolResultTest(kit.ContractCase):
    def test_a_tool_result_with_string_content_gives_tool_output(self):
        line = kit.user([kit.tool_result("[main 1a2b3c4] Add the cache\n 1 file changed")])

        self.assertEqual(self.signals_of(line), [("tool_output", "[main 1a2b3c4] Add the cache\n 1 file changed")])

    def test_a_tool_result_whose_content_is_text_blocks_gives_their_texts_joined_by_newlines(self):
        url = "https://git.example.test/team/demo/-/merge_requests/7"
        line = kit.user([kit.tool_result([kit.text_block("created " + url), kit.text_block("done")])])

        self.assertEqual(self.signals_of(line), [("tool_output", "created " + url + "\ndone")])

    def test_text_and_tool_results_in_one_entry_keep_their_block_order(self):
        line = kit.user([
            kit.text_block("Before the output"),
            kit.tool_result("output one"),
            kit.text_block("After the output"),
            kit.tool_result("output two"),
        ])

        self.assertEqual(self.signals_of(line), [
            ("prompt", "Before the output"), ("tool_output", "output one"), ("prompt", "After the output"),
            ("tool_output", "output two"),
        ])


if __name__ == "__main__":
    unittest.main()
