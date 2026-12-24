"""The mention neutralizer of the Claude adapter: `Harness.neutralize(text)`.

The model program treats an `@path` token in its input as a file reference and opens it, so the text sent to it must
hold no ASCII "@". Every "@" is replaced by one different character, and every other character stays. Only the model
input changes, and the model's own output is never touched. Which character stands in is not pinned.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract_kit as kit  # noqa: E402

MARKER = "[worklog-report-job]"

# Ways an "@" can appear in recorded text: before a path, in backticks, inside an address, at the very start, several
# in one line, alone, doubled and trailing.
FORMS = (
    "Please read @notes.md today",
    "Check the file `@src/app.py` carefully",
    "Mail alice@example.test about it",
    "@~/Documents/plan.md has the details",
    "Compare @a.md with @b.md and c@d.test @e",
    "Type @ and then a name",
    "Double @@mention and a trailing one@",
    "@",
    "@@@",
)


class NeutralizeTest(kit.ContractCase):
    def assert_one_for_one(self, original):
        cleaned = self.claude().neutralize(original)

        self.assertIsInstance(cleaned, str)
        self.assertNotIn("@", cleaned)
        self.assertEqual(len(cleaned), len(original), "one character for each character: %r" % cleaned)
        for position, (before, after) in enumerate(zip(original, cleaned)):
            if before != "@":
                self.assertEqual(after, before, "position %d of %r changed to %r" % (position, original, cleaned))

    def test_every_at_sign_in_every_form_is_replaced_by_one_other_character(self):
        for text in FORMS:
            with self.subTest(text=text):
                self.assert_one_for_one(text)

    def test_text_without_an_at_sign_is_returned_unchanged(self):
        accented = "caf%s and %s and %s" % (kit.E_ACUTE, kit.CJK_TEXT, kit.EMOJI)
        for text in ("", "plain words", "line one\nline two\n", accented, "  padded  "):
            with self.subTest(text=text):
                self.assertEqual(self.claude().neutralize(text), text)

    def test_look_alike_characters_already_in_the_text_are_left_alone(self):
        self.assert_one_for_one("full width %s and zero width %s are kept, a real @mention is not"
                                % (kit.FULLWIDTH_AT, kit.ZERO_WIDTH_SPACE))

    def test_a_whole_job_prompt_keeps_its_first_line_its_layout_and_every_other_character(self):
        prompt = "\n".join([
            MARKER, "You are running non-interactively as a scheduled job.", "", "# Report rules", "",
            "@body-start sentinel, mail rules@example.test and `@notes.md`", "", "# Digest", "",
            "## demo", "- 2026-12-14 | 1 prompts", "  Asked:", "    - Review @notes.md and ping bob@example.test",
        ])

        cleaned = self.claude().neutralize(prompt)

        self.assertEqual(cleaned.splitlines()[0], MARKER)
        self.assert_one_for_one(prompt)
        self.assertEqual(cleaned.count("\n"), prompt.count("\n"))

    def test_neutralizing_twice_changes_nothing_more(self):
        adapter = self.claude()
        once = adapter.neutralize("Review @notes.md and ping bob@example.test")

        self.assertEqual(adapter.neutralize(once), once)


if __name__ == "__main__":
    unittest.main()
