"""Where the data directory is: WORKLOG_HOME, else $XDG_DATA_HOME/worklog, else ~/.local/share/worklog.

The directories that must not be selected hold a planted report of the last Friday: reading it would suppress the
model run, and writing there would change the tree.
"""

import os
import unittest

from wl_acc_support import (AcceptanceCase, FRIDAYS, Step, make_private_dirs, plugin_launch, snapshot, write_file)

LAST, NEXT = FRIDAYS["last"], FRIDAYS["next"]
DAY = "2026-12-17"
DEFAULT_DIR = os.path.join("home", ".local", "share", "worklog")
MODEL_REPORT = "- Shipped the planned reporting work.\n"


def plant_data(w, directory):
    """Existing data in a directory that must not be selected (`directory` is relative to the world)."""
    root = os.path.join(w.run, directory)
    for relative, content in ((os.path.join("reports", LAST + ".md"), "- Planted report bullet.\n"),
                              (os.path.join("logs", "worklog.log"), "2026-12-01T00:00:00-06:00 planted line\n")):
        path = os.path.join(root, relative)
        make_private_dirs(os.path.dirname(path), w.run)
        write_file(path, content)


class DataDirectory(AcceptanceCase):

    def check(self, env, selected, planted):
        """Every command uses `selected` (relative to the world) and leaves the planted directories alone."""
        w = self.world()
        t = w.transcript(cwd=w.make_repo("alpha"), session="real")
        t.user("Real work", f"{DAY}T10:00:00")
        w.add_transcript("-work-alpha", "real", t, f"{DAY}T10:00:00")
        for directory in planted:
            plant_data(w, directory)
        env = {name: value.replace("<run>", w.run) if value else value for name, value in env.items()}
        outcome = w.execute(plugin_launch(), [
            Step("digest", "--json", env=env), Step("weekly", env=env), Step("report", env=env),
            Step("save", "--from", "2026-12-10", stdin="- Mine\n", env=env)])
        self.assertEqual([result.status for result in outcome.results], [0] * 4, outcome.stderr())

        reports = os.path.join(selected, "reports")
        self.assertEqual(outcome.json_out(0)["report_path"], os.path.join(w.run, reports, NEXT + ".draft.md"))
        self.assertEqual(outcome.text(os.path.join(reports, LAST + ".md")), MODEL_REPORT)
        self.assertIn("No work sessions", outcome.text(os.path.join(reports, NEXT + ".draft.md")))
        self.assertTrue(outcome.exists(os.path.join(reports, "2026-12-10--2026-12-21.md")))
        call = outcome.model_call(1)
        self.assertEqual(call["cwd"], os.path.join(w.run, selected))
        self.assertIn("Real work", call["stdin"])
        for directory in planted:
            before = snapshot(os.path.join(w.template, directory))
            after = {path: outcome.tree[os.path.join(directory, path)] for path in outcome.under(directory)}
            self.assertTrue(before)
            self.assert_same_tree(before, after)

    def test_xdg_data_home_holds_all_data_and_existing_default_data_is_left_alone(self):
        for name, unset in (("unset", None), ("empty", "")):
            with self.subTest(worklog_home=name):
                self.check({"WORKLOG_HOME": unset, "XDG_DATA_HOME": "<run>/new/share"}, "new/share/worklog",
                           (DEFAULT_DIR,))

    def test_worklog_home_wins_over_an_absolute_xdg_data_home(self):
        for name, value, selected in (("absolute", "<run>/worklog", "worklog"), ("tilde", "~/mine", "home/mine"),
                                      ("relative", "mine", "cwd/mine")):
            with self.subTest(worklog_home=name):
                self.check({"WORKLOG_HOME": value, "XDG_DATA_HOME": "<run>/xdg"}, selected,
                           (DEFAULT_DIR, "xdg/worklog"))

    def test_an_empty_or_relative_xdg_data_home_selects_the_default_directory(self):
        # Every place that a wrong reading of the values below could select.
        planted = ("cwd/worklog", "cwd/share/worklog", "share/worklog", "home/share/worklog", "cwd/~/share/worklog")
        for name, value, worklog_home in (("empty", "", None), ("relative", "share", None),
                                          ("parent", "../share", None), ("tilde", "~/share", None),
                                          ("relative with an empty WORKLOG_HOME", "share", "")):
            with self.subTest(xdg_data_home=name):
                self.check({"WORKLOG_HOME": worklog_home, "XDG_DATA_HOME": value}, DEFAULT_DIR, planted)


if __name__ == "__main__":
    unittest.main()
