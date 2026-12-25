"""Where the data directory is, seen through the entry point.

`WORKLOG_HOME` when non-empty, else `$XDG_DATA_HOME/worklog` when `XDG_DATA_HOME` is an absolute path as given, else
`~/.local/share/worklog`. Everything the tool stores follows that one directory, and the other candidates are neither
used nor mentioned. Every test runs `scripts/worklog` as a child process whose HOME and working directory are temporary,
then looks for stored data in the whole temporary tree, so data in a wrong place is found and named.
"""

import json
import os
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract_kit as kit  # noqa: E402

SESSION_ID = "sess-data-dir"
STORED_NAMES = frozenset(["sessions", "reports", "logs", "state.json"])  # the first and the last must not appear
FRIDAY = "2026-12-18"
AFTER_THAT_FRIDAY = "2026-12-22T12:00:00"
DRAFT = os.path.join("reports", "2026-12-25.draft.md")


def files_under(directory):
    """Every file below the directory as {relative path: bytes}."""
    found = {}
    for parent, _directories, names in os.walk(directory):
        for name in names:
            path = os.path.join(parent, name)
            with open(path, "rb") as handle:
                found[os.path.relpath(path, directory)] = handle.read()
    return found


class DataDirectoryCase(kit.ContractCase):
    def setUp(self):
        super().setUp()
        self.xdg_data_home = os.path.join(self.root, "xdg")
        self.xdg_directory = os.path.join(self.xdg_data_home, "worklog")
        self.default_directory = os.path.join(self.home, ".local", "share", "worklog")
        self.transcript = os.path.join(self.claude_home, "projects", "-work-demo", SESSION_ID + ".jsonl")
        lines = [kit.user("Tidy the loader module"),
                 kit.assistant("The loader module is tidy.", timestamp="2026-12-14T10:05:00.000Z")]
        kit.write_text(self.transcript, "".join(json.dumps(line) + "\n" for line in lines))

    def run_entry(self, *args, stdin=b""):
        env = dict(os.environ, WORKLOG_NOW=AFTER_THAT_FRIDAY)
        return subprocess.run([sys.executable, kit.ENTRY_PATH] + list(args), input=stdin, capture_output=True, env=env,
                              cwd=self.root, timeout=120)

    def save_draft_in(self, directory):
        """Store a draft, which must land in the directory; the command prints its path and nothing else."""
        done = self.run_entry("save", stdin=b"- Tidied the loader module\n")
        self.assertEqual((done.returncode, done.stdout.decode("utf-8"), done.stderr),
                         (0, os.path.join(directory, DRAFT) + "\n", b""))

    def data_directories(self):
        """Every directory in the temporary tree that holds something the tool stores."""
        return sorted(parent for parent, directories, names in os.walk(self.root)
                      if STORED_NAMES.intersection(directories + names))

    def assert_draft_stored_only_in(self, directory):
        self.save_draft_in(directory)

        self.assertEqual(self.data_directories(), [directory])
        self.assertEqual(list(files_under(directory)), [DRAFT])


class DataDirectoryChoiceTest(DataDirectoryCase):
    def test_a_worklog_home_wins_over_an_absolute_xdg_data_home(self):
        self.use_env(XDG_DATA_HOME=self.xdg_data_home)

        self.assert_draft_stored_only_in(self.worklog_home)

    def test_a_worklog_home_that_is_not_absolute_as_given_is_still_expanded_and_used(self):
        for value, directory in (("~/own", os.path.join(self.home, "own")), ("own", os.path.join(self.root, "own"))):
            with self.subTest(worklog_home=value):
                self.use_env(WORKLOG_HOME=value, XDG_DATA_HOME=self.xdg_data_home)

                self.assert_draft_stored_only_in(directory)
                shutil.rmtree(directory)

    def test_an_absolute_xdg_data_home_is_used_when_worklog_home_is_unset(self):
        self.use_env(WORKLOG_HOME=None, XDG_DATA_HOME=self.xdg_data_home)

        self.assert_draft_stored_only_in(self.xdg_directory)

    def test_an_absolute_xdg_data_home_is_used_when_worklog_home_is_empty(self):
        self.use_env(WORKLOG_HOME="", XDG_DATA_HOME=self.xdg_data_home)

        self.assert_draft_stored_only_in(self.xdg_directory)

    def test_an_unset_empty_or_relative_xdg_data_home_leaves_the_default_directory(self):
        for value in (None, "", "share", "~/share"):
            with self.subTest(xdg_data_home=value):
                self.use_env(WORKLOG_HOME=None, XDG_DATA_HOME=value)

                self.assert_draft_stored_only_in(self.default_directory)
                shutil.rmtree(self.default_directory)


class XdgDataDirectoryTest(DataDirectoryCase):
    """What follows the chosen directory once `XDG_DATA_HOME` selects it."""

    def use_xdg(self, **overrides):
        self.use_env(WORKLOG_HOME=None, XDG_DATA_HOME=self.xdg_data_home, **overrides)

    def test_the_weekly_job_keeps_everything_and_runs_the_model_in_the_xdg_directory(self):
        model = kit.FakeProgram(self.bin_dir, "failing-model", stderr="no model today\n", exit_code=3)
        kit.write_text(os.path.join(self.claude_home, "skills", "weekly-report", "SKILL.md"), "# Rules\n")
        self.use_xdg(WORKLOG_CLAUDE_BIN=model.path)

        done = self.run_entry("weekly")

        # A failed model run leaves a digest and a log line behind, and nothing else.
        self.assertEqual(done.returncode, 1, done.stderr[-400:])
        self.assertEqual(self.data_directories(), [self.xdg_directory])
        self.assertEqual(sorted(os.listdir(self.xdg_directory)), ["logs", "reports"])
        self.assertEqual(os.listdir(os.path.join(self.xdg_directory, "reports")), [FRIDAY + ".digest.md"])
        self.assertEqual([os.path.realpath(call["cwd"]) for call in model.calls()], [self.xdg_directory])

    def test_data_in_the_default_directory_is_neither_moved_nor_changed_nor_mentioned(self):
        self.use_env(WORKLOG_HOME=None)
        self.save_draft_in(self.default_directory)
        before = files_under(self.default_directory)
        self.use_xdg()

        self.save_draft_in(self.xdg_directory)

        self.assertEqual(files_under(self.default_directory), before)
        # Only the new draft: a log file here would hold a message about the other directory.
        self.assertEqual(sorted(files_under(self.xdg_directory)), sorted(before))


if __name__ == "__main__":
    unittest.main()
