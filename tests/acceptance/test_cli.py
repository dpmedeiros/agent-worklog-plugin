"""What the command line offers, what it no longer has, and that the package brings no hook."""

import json
import os
import re
import stat
import unittest

from wl_acc_support import AcceptanceCase, Step, plugin_cli, plugin_launch, plugin_root, read_file

COMMANDS = {"digest", "report", "save", "weekly", "install", "uninstall"}
SKIP_REPLY = ("Worklog will leave this conversation out of every report from now on. Reports already written are "
              "unchanged. A new conversation is reported again, also one started with /clear or forked after /compact.")


def words(text):
    return " ".join(text.split())


class CommandLine(AcceptanceCase):

    def assert_usage_error(self, w, *args, stdin=None):
        with self.subTest(args=args):
            outcome = w.execute(plugin_launch(), [Step(*args, stdin=stdin)])
            self.assertEqual((outcome.status(), outcome.stdout()), (2, ""))
            self.assertIn("usage: worklog", outcome.stderr())
            self.assertNotIn("Traceback", outcome.stderr())
            self.assert_read_only(outcome)

    def test_help_names_exactly_the_commands_that_exist(self):
        w = self.world()
        outcome = w.execute(plugin_launch(), [Step("--help")])
        self.assert_ok(outcome)
        listed = set(re.findall(r"^ {4}([a-z]+)(?= |$)", outcome.stdout(), re.MULTILINE))
        self.assertEqual(listed, COMMANDS)

    def test_the_commands_of_the_recording_design_are_gone(self):
        w = self.world()
        transcript = w.add_transcript("-work-alpha", "s", b"{}\n", "2026-12-20T10:00:00")
        payload = json.dumps({"session_id": "s", "transcript_path": transcript, "hook_event_name": "SessionEnd"})
        for args in (("record",), ("record", "--wait"), ("extract", transcript), ("sweep",), ("window",),
                     ("cleanup",)):
            self.assert_usage_error(w, *args, stdin=payload)

    def test_the_options_of_the_recording_design_are_gone(self):
        w = self.world()
        for args in (("digest", "--week", "last"), ("report", "--week", "last"), ("save", "--week", "last"),
                     ("report", "--catch-up"), ("save", "--draft"), ("weekly", "--force"),
                     ("weekly", "--from", "2026-12-01"),
                     ("digest", "--force"), ("digest", "--since", "2026-12-01"), ("digest", "--all"),
                     ("weekly", "--dry-run"), ("weekly", "--if-due"), ("weekly", "--keep-weeks", "4")):
            self.assert_usage_error(w, *args, stdin="- A bullet\n")


class Package(AcceptanceCase):

    def test_the_program_is_scripts_worklog_and_there_is_no_top_level_bin(self):
        """claude.ai and Cowork refuse a plugin that has a top-level `bin`."""
        root = plugin_root(plugin_cli())
        self.assertFalse(os.path.lexists(os.path.join(root, "bin")), "a top-level bin")
        entry = os.path.join(root, "scripts", "worklog")
        self.assertTrue(os.path.lexists(entry), entry)
        mode = os.lstat(entry).st_mode
        self.assertTrue(stat.S_ISREG(mode), "a regular file, not a symlink")
        self.assertEqual(mode & 0o111, 0o111, "executable")
        self.assertEqual(os.path.realpath(plugin_cli()), os.path.realpath(entry), "the program under test")

    def test_the_package_has_no_hook(self):
        root = plugin_root(plugin_cli())
        self.assertFalse(os.path.lexists(os.path.join(root, "hooks")))
        for manifest in ("plugin.json", os.path.join(".claude-plugin", "plugin.json")):
            self.assertNotIn("hooks", json.loads(read_file(os.path.join(root, manifest))))

    def test_the_skip_command_gives_the_documented_reply_and_only_the_user_can_start_it(self):
        path = os.path.join(plugin_root(plugin_cli()), "commands", "skip.md")
        self.assertTrue(os.path.isfile(path), path)
        _empty, frontmatter, body = re.split(r"^---\n", read_file(path), maxsplit=2, flags=re.MULTILINE)
        self.assertRegex(frontmatter, r"(?m)^description: *\S")
        self.assertRegex(frontmatter, r"(?m)^disable-model-invocation: *true *$")
        self.assertTrue(words(body).endswith(" " + SKIP_REPLY), body)

    def test_the_documents_name_only_the_full_skip_command(self):
        for name in ("README.md", "PRIVACY.md"):
            with self.subTest(document=name):
                text = read_file(os.path.join(plugin_root(plugin_cli()), name))
                self.assertIn("/worklog:skip", text)
                self.assertNotRegex(text, r"(?<![\w/])/skip\b")


if __name__ == "__main__":
    unittest.main()
