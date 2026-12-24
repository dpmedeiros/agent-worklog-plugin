"""Which model binary a report runs: WORKLOG_CLAUDE_BIN, else claude_bin in config.json. See test_diff_report.py for
neither.

Each fake model answers with its own bullet, so the report tells which one ran.
"""

import os
import unittest

from wl_acc_schedule import Machine, read_bytes
from wl_acc_support import AcceptanceCase, FAKE_MODEL, FRIDAYS, Step, plugin_launch, write_file

LAST = FRIDAYS["last"]
SAVED, VARIABLE = "the saved binary", "the variable"
NO_VARIABLE = {"WORKLOG_CLAUDE_BIN": None}


def answering(name):
    return FAKE_MODEL.replace("Shipped the planned reporting work.", f"Written by {name}.")


class SavedBinary(AcceptanceCase):

    def machine(self):
        w = self.world(model=False)
        w.add_transcript("-work-alpha", "work", w.transcript().user("Build the exporter", "2026-12-17T09:00:00"),
                         "2026-12-17T10:00:00")
        self.saved = write_file(os.path.join(w.run, "saved", "claude"), answering(SAVED), 0o755)
        write_file(w.model_bin, answering(VARIABLE), 0o755)
        return Machine(w)

    def report_by(self, m, env):
        report = os.path.join(m.w.worklog, "reports", LAST + ".md")
        if os.path.exists(report):
            os.remove(report)
        run = m.run("weekly", env=env)
        self.assertEqual(run.status, 0, run.after.get("worklog/logs/worklog.log"))
        return read_bytes(report).decode()

    def test_the_job_runs_the_binary_that_install_saved_unless_the_variable_names_one(self):
        m = self.machine()
        run = m.install("cron", "--claude-bin", self.saved)
        self.assertEqual((run.status, run.stderr), (0, ""))
        for name, env, expected in (("unset", NO_VARIABLE, SAVED), ("empty", {"WORKLOG_CLAUDE_BIN": ""}, SAVED),
                                    ("set", {}, VARIABLE)):
            with self.subTest(variable=name):
                self.assertEqual(self.report_by(m, env), f"- Written by {expected}.\n")

    def test_a_damaged_config_fails_the_report_without_a_model_call_and_nothing_else(self):
        damaged = (("not JSON", '{"claude_bin": ', 0o600), ("not an object", "[]", 0o600),
                   ("wrong type", '{"claude_bin": 5}', 0o600), ("empty", '{"claude_bin": ""}', 0o600),
                   ("unreadable", "{}", 0o000))
        for name, content, mode in damaged:
            with self.subTest(config=name):
                m = self.machine()
                write_file(m.config_json, content, mode)
                # run_step and not Machine.run, whose snapshot could not read the unreadable file
                digest, report = (m.w.run_step(plugin_launch(), Step(command, env=NO_VARIABLE))
                                  for command in ("digest", "weekly"))
                self.assertEqual(digest.status, 0, "a command that needs no model does not read the file")
                self.assertEqual(report.status, 1)
                self.assertEqual(report.after["model_calls"], 0)
                self.assertEqual(report.after["reports"], [LAST + ".digest.md"])
                self.assertIn(m.config_json, read_bytes(os.path.join(m.logs, "worklog.log")).decode())

                chosen = m.w.run_step(plugin_launch(), Step("weekly"))
                self.assertEqual(chosen.status, 0, "with WORKLOG_CLAUDE_BIN the file is not read at all")
                self.assertEqual(chosen.after["model_calls"], 1)


if __name__ == "__main__":
    unittest.main()
