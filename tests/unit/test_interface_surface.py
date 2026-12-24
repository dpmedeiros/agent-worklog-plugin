"""The neutral types and the Harness interface, and what the Claude adapter exposes of them.

The core owns `Signal`, `Entry`, `Transcript`, `ModelRun` and `Harness` (module worklog.core). The adapter yields
`Entry` values made of `Signal` values, one per transcript entry it counts.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract_kit as kit  # noqa: E402

HARNESS_METHODS = (
    "transcripts", "transcript", "is_scratch", "entries", "model_run", "neutralize", "rules_override",
)
REMOVED_METHODS = ("hook_transcript", "is_scratch_record")  # they served the hook and the stored records


class NeutralTypesTest(kit.ContractCase):
    def test_signal_is_a_named_tuple_of_kind_and_text(self):
        signal = self.core_attr("Signal")

        self.assertTrue(issubclass(signal, tuple))
        self.assertEqual(signal._fields, ("kind", "text"))

    def test_entry_is_a_named_tuple_of_stamp_cwd_branch_and_signals(self):
        entry = self.core_attr("Entry")

        self.assertTrue(issubclass(entry, tuple))
        self.assertEqual(entry._fields, ("stamp", "cwd", "branch", "signals"))

    def test_transcript_is_a_named_tuple_of_path_session_id_and_project(self):
        transcript = self.core_attr("Transcript")

        self.assertTrue(issubclass(transcript, tuple))
        self.assertEqual(transcript._fields, ("path", "session_id", "project"))

    def test_model_run_is_a_named_tuple_of_argv_and_timeout_seconds(self):
        model_run = self.core_attr("ModelRun")

        self.assertTrue(issubclass(model_run, tuple))
        self.assertEqual(model_run._fields, ("argv", "timeout_seconds"))


class HarnessInterfaceTest(kit.ContractCase):
    def test_the_core_owns_a_harness_interface_with_the_seven_methods_a_report_needs(self):
        harness = self.core_attr("Harness")

        for name in HARNESS_METHODS:
            with self.subTest(method=name):
                self.assertTrue(callable(getattr(harness, name, None)), "core.Harness has no method %s" % name)

    def test_the_claude_adapter_provides_every_harness_method(self):
        adapter = self.claude()

        for name in HARNESS_METHODS:
            with self.subTest(method=name):
                self.assertTrue(callable(getattr(adapter, name, None)), "the Claude adapter has no method %s" % name)

    def test_neither_the_interface_nor_the_adapter_keeps_a_method_for_the_hook_or_for_records(self):
        for owner in (self.core_attr("Harness"), self.claude()):
            for name in REMOVED_METHODS:
                with self.subTest(owner=owner, method=name):
                    self.assertFalse(hasattr(owner, name))

    def test_the_claude_adapter_has_a_non_empty_name(self):
        name = self.claude().name

        self.assertIsInstance(name, str)
        self.assertTrue(name)


class EntryStreamShapeTest(kit.ContractCase):
    """One rich transcript that holds every kind of signal."""

    def rich_entries(self):
        return self.read_entries(
            kit.user(kit.command_wrapper("goal", "Ship the demo")),
            kit.user("/weekly-report last"),
            kit.user("Tidy the loader"),
            kit.user(kit.command_wrapper("worklog:skip")),
            kit.user([kit.tool_result("ok")]),
            kit.assistant([
                kit.text_block("Done."),
                kit.tool_use("Edit", {"file_path": "/work/demo/a.py"}),
                kit.tool_use("Agent", {"prompt": "look"}),
                kit.tool_use("Skill", {"skill": "weekly-report"}),
                kit.tool_use("Bash", {"command": "ls"}),
            ]),
        )

    def test_entries_are_core_entries_and_their_signals_a_tuple_of_core_signals(self):
        entry_type = self.core_attr("Entry")
        signal_type = self.core_attr("Signal")

        entries = self.rich_entries()

        self.assertEqual(len(entries), 6)
        for entry in entries:
            self.assertIsInstance(entry, entry_type)
            self.assertIsInstance(entry.signals, tuple)
            for signal in entry.signals:
                self.assertIsInstance(signal, signal_type)

    def test_the_adapter_uses_exactly_the_signal_kinds_of_the_table(self):
        kinds = set(signal.kind for entry in self.rich_entries() for signal in entry.signals)

        self.assertEqual(kinds, kit.SIGNAL_KINDS)

    def test_text_is_none_for_subagent_report_tool_and_report_request_and_a_string_for_every_other_kind(self):
        for entry in self.rich_entries():
            for signal in entry.signals:
                if signal.kind in kit.SIGNALS_WITH_ANY_TEXT:
                    continue
                with self.subTest(kind=signal.kind):
                    if signal.kind in kit.SIGNALS_WITHOUT_TEXT:
                        self.assertIsNone(signal.text)
                    else:
                        self.assertIsInstance(signal.text, str)


if __name__ == "__main__":
    unittest.main()
