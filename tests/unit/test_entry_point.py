"""The entry point `scripts/worklog`.

`main()` sets `sys.dont_write_bytecode`, adds `<realpath of __file__>/../lib` to `sys.path` and wires the adapters. The
tests of the file itself, of `main()` in this process and of a start through a symlink guard that set-up. The report
runs show where the rules come from: `$CLAUDE_HOME` when it is non-empty, else the skill bundled with the plugin.
The digest runs show which shell commands make a session a report session. The last class pins that the commands
and options of the version with a hook are gone.
"""

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract_kit as kit  # noqa: E402
import session_kit as sessions  # noqa: E402
from session_kit import answered, said  # noqa: E402

AT = "2026-12-22T12:00:00"  # the week that closed on December 18 has no report yet
WORKED, CHANGED = "2026-12-14T10:00:00-05:00", "2026-12-14T10:05:00-05:00"
REMOVED_COMMANDS = (
    ("record",), ("record", "--wait"), ("extract", "transcript.jsonl"), ("sweep",), ("window",), ("cleanup",),
)
REMOVED_OPTIONS = (
    ("digest", "--week", "last"), ("report", "--week", "2026-12-18"), ("save", "--week", "current"),
    ("report", "--catch-up"), ("save", "--draft"), ("digest", "--since", "2026-12-01"), ("digest", "--all"),
    ("weekly", "--dry-run"), ("weekly", "--if-due"), ("weekly", "--keep-weeks", "4"),
)


def package_modules():
    return sorted(name for name in sys.modules if name == "worklog" or name.startswith("worklog."))


class EntryFileTest(kit.ContractCase):
    def test_the_first_line_is_the_env_python3_shebang(self):
        first = kit.read_text(kit.ENTRY_PATH).splitlines()[0]

        self.assertEqual(first, "#!/usr/bin/env python3")

    def test_the_file_is_an_executable_regular_file(self):
        self.assertTrue(os.path.isfile(kit.ENTRY_PATH) and not os.path.islink(kit.ENTRY_PATH))
        self.assertTrue(os.access(kit.ENTRY_PATH, os.X_OK), "%s is not executable" % kit.ENTRY_PATH)

    def test_loading_the_file_as_a_module_runs_nothing_writes_nothing_and_loads_no_package_module(self):
        before = sorted(os.listdir(self.root))
        out, err = io.StringIO(), io.StringIO()

        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.dict(sys.modules))
            for name in package_modules():
                del sys.modules[name]
            stack.enter_context(mock.patch.object(sys, "argv", ["worklog"]))
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            try:
                module = kit.load_entry_module(kit.ENTRY_PATH)
            except SystemExit as stop:
                self.fail("importing the entry point called sys.exit(%r)" % (stop.code,))
            loaded = package_modules()

        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""))
        self.assertEqual(sorted(os.listdir(self.root)), before)
        self.assertEqual(loaded, [], "importing the entry point must not load the package; main() does that")
        self.assertTrue(callable(getattr(module, "main", None)), "the entry point has no main()")


class MainInProcessTest(kit.ContractCase):
    """Run `main(["digest"])` in this process, without any transcript, and look at what it set up."""

    def run_main(self, entry_path):
        module = kit.load_entry_module(entry_path)
        self.assertTrue(callable(getattr(module, "main", None)), "the entry point has no main()")
        lib_real = os.path.realpath(kit.LIB_DIR)
        path_without_lib = [p for p in sys.path if os.path.realpath(p or ".") != lib_real]
        outcome = {}
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.dict(sys.modules))
            stack.enter_context(mock.patch.object(sys, "path", path_without_lib))
            stack.enter_context(mock.patch.object(sys, "dont_write_bytecode", False))
            stack.enter_context(mock.patch.object(sys, "pycache_prefix", os.path.join(self.root, "pycache")))
            stack.enter_context(mock.patch.object(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="utf-8")))
            stack.enter_context(mock.patch.object(sys, "stderr", io.TextIOWrapper(io.BytesIO(), encoding="utf-8")))
            for name in package_modules():
                del sys.modules[name]
            try:
                code = module.main(["digest"])
            except SystemExit as stop:
                code = stop.code
            except ImportError as error:
                self.fail("main() could not import the package from <realpath of the entry>/../lib: %s" % error)
            outcome.update(code=code, dont_write_bytecode=sys.dont_write_bytecode, path=list(sys.path),
                           modules=package_modules())
        self.assertIn(outcome["code"], (0, None))
        return outcome

    def symlink_to_entry(self):
        link = os.path.join(self.make_dir("links"), "worklog")
        os.symlink(kit.ENTRY_PATH, link)
        return link

    def test_main_sets_dont_write_bytecode_so_that_no_pycache_lands_in_the_plugin(self):
        self.assertTrue(self.run_main(kit.ENTRY_PATH)["dont_write_bytecode"])

    def test_main_adds_the_lib_directory_beside_the_real_entry_point_to_sys_path(self):
        outcome = self.run_main(kit.ENTRY_PATH)

        self.assertIn(os.path.realpath(kit.LIB_DIR), [os.path.realpath(p or ".") for p in outcome["path"]])

    def test_main_finds_lib_from_the_realpath_when_it_is_started_through_a_symlink(self):
        outcome = self.run_main(self.symlink_to_entry())

        self.assertIn(os.path.realpath(kit.LIB_DIR), [os.path.realpath(p or ".") for p in outcome["path"]])

    def test_main_wires_the_core_and_the_claude_adapter(self):
        modules = self.run_main(kit.ENTRY_PATH)["modules"]

        self.assertIn(kit.CORE_MODULE, modules)
        self.assertIn(kit.CLAUDE_MODULE, modules)


class StartThroughSymlinkTest(sessions.SessionCase):
    """The installed shape: the entry point reached through a symlink, as the scheduled job reaches it."""

    def test_a_digest_through_a_symlink_lists_the_session_and_prints_nothing_else(self):
        link = os.path.join(self.make_dir("links"), "worklog")
        os.symlink(kit.ENTRY_PATH, link)
        self.add_session("sess-entry", said(WORKED, "Tidy the loader module"), changed=CHANGED)

        done = subprocess.run([sys.executable, link, "digest", "--json"], stdin=subprocess.DEVNULL, capture_output=True,
                              env=dict(os.environ, WORKLOG_NOW=AT, TZ=sessions.EASTERN), cwd=self.root, timeout=120)

        self.assertEqual((done.returncode, done.stderr), (0, b""))
        listed = json.loads(done.stdout)["sessions"]
        self.assertEqual([session["session_id"] for session in listed], ["sess-entry"])


class ReportShellCommandTest(sessions.SessionCase):
    """Whether a session whose only activity after its prompt is one shell command counts as work.

    A digest lists only sessions of work. An ordinary session stands beside each one, so that an empty list fails."""

    def assert_kind(self, command, wanted):
        self.add_session("sess-control", said(WORKED, "Tidy the loader module"), changed=CHANGED)
        self.add_session("sess-shell", said(WORKED, "Write up my week"),
                         answered(WORKED, [kit.tool_use("Bash", {"command": command})]), changed=CHANGED)

        listed = {"sess-control", "sess-shell"} if wanted == "work" else {"sess-control"}
        self.assertEqual(set(self.prompts(at=AT)), listed)

    def test_a_report_command_of_a_quoted_worklog_path_makes_a_report_session(self):
        commands = (  # bin/worklog is the place up to version 0.1.1, which older transcripts name
            '"/a b/bin/worklog" digest', "'/a b/bin/worklog' report", '"/a b/bin/worklog" save --draft',
            '"/a b/scripts/worklog" digest', "'/a b/scripts/worklog' report", '"/a b/scripts/worklog" save',
            '"/a b/skills/weekly-report/../../scripts/worklog" digest --dates',
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_kind(command, "report")

    def test_a_report_command_of_an_unquoted_worklog_path_makes_a_report_session(self):
        commands = ("worklog digest", "/a/bin/worklog report", "cat draft.md | worklog save --draft",
                    "/a/scripts/worklog digest --json", "cat draft.md | /a/scripts/worklog save")
        for command in commands:
            with self.subTest(command=command):
                self.assert_kind(command, "report")

    def test_other_commands_and_lookalikes_of_a_quoted_worklog_path_leave_a_work_session(self):
        commands = (
            '"/a b/bin/worklog" sweep', '"/a b/bin/worklog" window', '"/a b/bin/worklog" reporter',
            '"/a b/bin/worklog"" save', '"/a b/bin/worklog-old" save',
            '"/a b/scripts/worklog" install', '"/a b/scripts/worklog-old" save',
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_kind(command, "work")


class ReportRulesThroughEntryPointTest(kit.ContractCase):
    """Where the report rules come from, seen through the entry point.

    A non-empty `$CLAUDE_HOME` supplies them, else the skill bundled with the plugin the real entry point belongs to.
    Neither place stands in for the other, and `~/.claude` is never read for rules. Each test runs a temporary copy of
    the plugin and puts a differently marked skill in every place that must not be used."""

    FRIDAY = "2026-12-18"
    CLOSED_AT = "2026-12-22T12:00:00"
    REPORT_TEXT = "- Tidied the loader module\n"

    def setUp(self):
        super().setUp()
        lines = [kit.user("Tidy the loader module"), kit.assistant("The loader module is tidy.")]
        for home in (self.claude_home, os.path.join(self.home, ".claude")):  # the one in use depends on CLAUDE_HOME
            kit.write_text(os.path.join(home, "projects", "-work-demo", "sess-entry.jsonl"),
                           "".join(json.dumps(line) + "\n" for line in lines))
        self.model = kit.FakeProgram(self.bin_dir, "fake-model", stdout=self.REPORT_TEXT)
        self.plugin = os.path.join(self.root, "plugin")
        for name in ("scripts", "lib"):
            shutil.copytree(os.path.join(kit.REPO_ROOT, name), os.path.join(self.plugin, name),
                            ignore=shutil.ignore_patterns("__pycache__"))
        self.entry = os.path.join(self.plugin, "scripts", "worklog")

    def report(self):
        """Report the week that closed on FRIDAY, as the scheduled job does."""
        env = dict(os.environ, WORKLOG_NOW=self.CLOSED_AT, WORKLOG_CLAUDE_BIN=self.model.path)
        return subprocess.run([sys.executable, self.entry, "weekly"], stdin=subprocess.DEVNULL, capture_output=True,
                              env=env, cwd=self.root, timeout=120)

    def write_skill(self, directory, marker):
        text = "---\nname: weekly-report\ndescription: demo\n---\n# Rules\n\n%s\n" % marker
        kit.write_text(os.path.join(directory, "skills", "weekly-report", "SKILL.md"), text)

    def report_file(self, suffix):
        return os.path.join(self.worklog_home, "reports", self.FRIDAY + suffix)

    def write_every_skill(self):
        self.write_skill(self.claude_home, "RULES-FROM-CLAUDE-HOME")
        self.write_skill(self.plugin, "RULES-FROM-THE-PLUGIN")
        self.write_skill(os.path.join(self.home, ".claude"), "RULES-FROM-THE-DEFAULT")

    def remove_skill(self, directory):
        shutil.rmtree(os.path.join(directory, "skills"))

    def assert_reported_with_the_rules(self, done, wanted):
        self.assertEqual(done.returncode, 0, done.stderr[-400:] + self.log_text().encode("utf-8"))
        calls = self.model.calls()
        self.assertEqual(len(calls), 1, "the model should have run once, saw %r" % calls)
        self.assertEqual(re.findall(r"RULES-FROM-[A-Z-]+", calls[0]["stdin"]), [wanted])
        self.assertEqual(kit.read_text(self.report_file(".md")), self.REPORT_TEXT)

    def log_text(self):
        path = os.path.join(self.worklog_home, "logs", "worklog.log")
        return kit.read_text(path) if os.path.exists(path) else ""

    def assert_refused_without_a_model_call(self, done, selected):
        self.assertEqual(done.returncode, 1, "not refused; the model ran %d time(s)" % len(self.model.calls()))
        self.assertEqual(self.model.calls(), [])
        self.assertFalse(os.path.exists(self.report_file(".md")))
        self.assertTrue(os.path.isfile(self.report_file(".digest.md")), "the digest should be kept")
        named = re.findall(r"skill is unreadable \((.+?)\): ", self.log_text())
        self.assertEqual([os.path.normpath(path) for path in named],
                         [os.path.join(selected, "skills", "weekly-report")])

    def test_a_non_empty_claude_home_supplies_the_rules(self):
        self.write_every_skill()

        self.assert_reported_with_the_rules(self.report(), "RULES-FROM-CLAUDE-HOME")

    def test_an_unset_claude_home_takes_the_rules_bundled_with_the_plugin(self):
        self.use_env(CLAUDE_HOME=None)
        self.write_every_skill()

        self.assert_reported_with_the_rules(self.report(), "RULES-FROM-THE-PLUGIN")

    def test_the_rules_shipped_with_the_plugin_reach_the_model_when_claude_home_is_unset(self):
        self.use_env(CLAUDE_HOME=None)
        self.entry = kit.ENTRY_PATH
        rules = kit.read_text(os.path.join(kit.REPO_ROOT, "skills", "weekly-report", "references", "writing-rules.md"))

        done = self.report()

        self.assertEqual(done.returncode, 0, self.log_text())
        prompt = self.model.calls()[0]["stdin"]
        self.assertIn(self.claude().neutralize(rules.strip()), prompt)
        self.assertIn("\n# Weekly report\n", prompt)
        self.assertNotIn("\nname: weekly-report\n", prompt)

    def test_an_empty_claude_home_takes_the_rules_bundled_with_the_plugin(self):
        self.use_env(CLAUDE_HOME="")
        self.write_every_skill()

        self.assert_reported_with_the_rules(self.report(), "RULES-FROM-THE-PLUGIN")

    def test_a_symlinked_entry_point_takes_the_rules_bundled_with_its_real_plugin(self):
        self.use_env(CLAUDE_HOME=None)
        self.write_every_skill()
        link_root = os.path.dirname(self.make_dir("linked", "bin"))
        self.write_skill(link_root, "RULES-FROM-BESIDE-THE-LINK")
        link = os.path.join(link_root, "bin", "worklog")
        os.symlink(self.entry, link)
        self.entry = link

        self.assert_reported_with_the_rules(self.report(), "RULES-FROM-THE-PLUGIN")

    def test_a_missing_skill_under_the_claude_home_is_refused_and_no_other_skill_is_used(self):
        self.write_every_skill()
        self.remove_skill(self.claude_home)

        self.assert_refused_without_a_model_call(self.report(), self.claude_home)

    def test_a_missing_bundled_skill_is_refused_and_no_other_skill_is_used(self):
        self.use_env(CLAUDE_HOME=None)
        self.write_every_skill()
        self.remove_skill(self.plugin)

        self.assert_refused_without_a_model_call(self.report(), self.plugin)


class RemovedCommandLineTest(sessions.SessionCase):
    def test_the_commands_and_options_of_the_version_with_a_hook_are_usage_errors(self):
        for arguments in REMOVED_COMMANDS + REMOVED_OPTIONS:
            with self.subTest(arguments):
                done = self.run_entry(*arguments, at=AT, stdin=b"{}")

                self.assertEqual((done.returncode, done.stdout), (2, b""), done.stderr[-400:])
                self.assertIn(b"usage: ", done.stderr)
                self.assertFalse(os.path.exists(os.path.join(self.worklog_home, "sessions")))


if __name__ == "__main__":
    unittest.main()
