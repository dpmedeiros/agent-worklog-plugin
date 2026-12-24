"""The model binary a report runs: the variable, then `claude_bin` in config.json, and no other."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract_kit as kit  # noqa: E402
import scheduling_kit as sched  # noqa: E402

FRIDAY = "2026-12-18"
CLOSED_AT = "2026-12-22T12:00:00"
TRANSCRIPT_MTIME = 1797242400  # inside that window
DAMAGED = {
    "not JSON": b"{claude_bin", "an empty file": b"", "not UTF-8": b'{"claude_bin": "/caf\xe9"}', "an array": b"[]",
    "a string": b'"/x/claude"', "null": b"null", "a number for the binary": b'{"claude_bin": 7}',
    "an empty binary": b'{"claude_bin": ""}',
    "null for the binary": b'{"claude_bin": null}', "a list for the binary": b'{"claude_bin": ["/x/claude"]}',
}


class SavedBinaryCase(sched.SchedulingCase):
    def prepare(self, world, config=None):
        """A session to report, rules to report it by and working models, one of them on PATH; config.json as given."""
        claude_home = world.path("claude-home")
        sched.write_bytes(os.path.join(claude_home, "skills", "weekly-report", "SKILL.md"), b"# Rules\n\nBe brief.\n")
        world.transcript = os.path.join(claude_home, "projects", "-work-demo", "sess-config.jsonl")
        lines = [kit.user("Tidy the loader module"), kit.assistant("The loader module is tidy.")]
        sched.write_bytes(world.transcript, "".join(json.dumps(line) + "\n" for line in lines).encode())
        os.utime(world.transcript, (TRANSCRIPT_MTIME, TRANSCRIPT_MTIME))
        world.env.update(CLAUDE_HOME=claude_home, WORKLOG_NOW=CLOSED_AT)
        world.models = {
            "variable": world.add_model(world.path("variable-model")),
            "config": world.add_model(world.path("config-model")),
            "PATH": world.add_model(world.model),
        }
        if config is not None:
            sched.write_bytes(world.config, config)
        return world

    def report(self, world, **changes):
        """Report the week that closed on FRIDAY, as the scheduled job does."""
        return world.run("weekly", **changes)

    def models_run(self, world):
        return [name for name, path in world.models.items() for _ in range(world.model_calls(path))]

    def assert_failed_report_names_the_config(self, world, done):
        self.assertEqual(done.status, 1, "the report ran %r" % self.models_run(world))
        self.assertEqual(self.models_run(world), [])
        self.assertNotIn("Traceback", done.err)
        reports = os.path.join(world.data, "reports")
        self.assertEqual(os.listdir(reports), [FRIDAY + ".digest.md"])
        failures = [line for line in world.log_lines() if "report for %s failed" % FRIDAY in line]
        self.assertEqual(len(failures), 1, world.log_lines())
        self.assertIn(world.config, failures[0])
        self.assertNotRegex(failures[0], "(?i)model (run|exited)")


class BinaryOrderTest(SavedBinaryCase):
    def test_a_non_empty_variable_wins_over_the_config(self):
        cases = {
            "variable and config": (True, True, "variable"), "empty variable and config": (False, True, "config"),
            "variable and a damaged config": (True, b"{damaged", "variable"),
            "variable and no config": (True, None, "variable"),
        }

        def report_with(world, case):
            uses_variable, has_key, _wanted = case
            self.prepare(world)
            if isinstance(has_key, bytes):
                sched.write_bytes(world.config, has_key)
            elif has_key is not None:
                saved = {"other": 1, "claude_bin": world.models["config"]}
                sched.write_bytes(world.config, json.dumps(saved).encode())
            return self.report(world, WORKLOG_CLAUDE_BIN=world.models["variable"] if uses_variable else "")

        for name, world, (_variable, _key, wanted), done in self.table(cases, report_with):
            with self.subTest(name):
                self.assert_ok(done)
                self.assertEqual(self.models_run(world), [wanted])


class NoBinaryTest(SavedBinaryCase):
    def test_without_a_variable_or_a_saved_program_a_report_fails_and_says_what_to_do(self):
        """The `claude` on PATH works, so a report that searched PATH would succeed."""
        cases = {
            "scheduled, no config": ("weekly", None, {}), "scheduled, no key": ("weekly", b'{"other": 1}', {}),
            "scheduled, empty variable": ("weekly", None, {"WORKLOG_CLAUDE_BIN": ""}),
            "on request": ("report", None, {}),
        }

        def report_with(world, case):
            command, config, changes = case
            return self.prepare(world, config).run(command, **changes)

        for name, world, (command, _config, _changes), done in self.table(cases, report_with):
            with self.subTest(name):
                self.assertEqual((done.status, self.models_run(world)), (1, []))
                digest = FRIDAY + ".digest.md" if command == "weekly" else "2026-12-25.draft.digest.md"
                self.assertEqual(os.listdir(os.path.join(world.data, "reports")), [digest])
                reason = done.err if command == "report" else "".join(world.log_lines())
                self.assertIn("worklog install", reason)
                self.assertIn("WORKLOG_CLAUDE_BIN", reason)
                self.assertNotIn("Traceback", done.err)


class DamagedConfigTest(SavedBinaryCase):
    def test_a_damaged_config_fails_the_report_with_a_message_that_names_the_file(self):
        def report_with(world, config):
            return self.report(self.prepare(world, config))

        for name, world, _config, done in self.table(DAMAGED, report_with):
            with self.subTest(name):
                self.assert_failed_report_names_the_config(world, done)

    def test_a_damaged_config_refuses_an_install_with_a_message_that_names_the_file(self):
        def install_over(world, config):
            sched.write_bytes(world.config, config)
            world.add_scheduler("cron")
            world.before = world.snapshot()
            return world.run("install", "--scheduler", "cron")

        for name, world, _config, done in self.table(DAMAGED, install_over):
            with self.subTest(name):
                self.assert_refused(world, done, world.before, world.config)

    def test_a_config_without_the_key_does_not_refuse_an_install(self):
        world = self.world().add_scheduler("cron")
        sched.write_bytes(world.config, b'{"other": 1}')

        self.assert_ok(world.run("install", "--scheduler", "cron"))

        self.assertEqual(json.loads(sched.read_bytes(world.config)), {"other": 1, "claude_bin": world.model})

    def test_a_config_that_is_a_directory_fails_the_report(self):
        world = self.prepare(self.world())
        os.makedirs(world.config)

        self.assert_failed_report_names_the_config(world, self.report(world))

    @sched.needs_permissions
    def test_a_config_that_may_not_be_read_fails_the_report(self):
        world = self.prepare(self.world(), b"{}")
        os.chmod(world.config, 0)

        self.assert_failed_report_names_the_config(world, self.report(world))

    def test_commands_without_a_model_ignore_a_damaged_config(self):
        commands = {
            "digest": ("digest",), "digest as JSON": ("digest", "--json"), "save": ("save",),
            "uninstall": ("uninstall",),
        }

        def run_command(world, command):
            self.prepare(world, b"{damaged")
            return world.run(*command, stdin=b"- A bullet\n")

        for name, world, _command, done in self.table(commands, run_command):
            with self.subTest(name):
                self.assert_ok(done)
                self.assertNotIn("config.json", done.err + "".join(world.log_lines()))
                self.assertEqual(sched.read_bytes(world.config), b"{damaged")


if __name__ == "__main__":
    unittest.main()
