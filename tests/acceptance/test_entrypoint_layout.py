"""The entry point finds its own code from its own path, wherever it is started from.

The program is an entry point plus sibling modules. These tests run the same scenario from the entry point in the
checkout, whose results are checked against literal expectations, and then started in every way a real install starts
it:

  relocated   the whole plugin tree copied elsewhere (the path contains a space), so nothing may rely on where the
              tree was built;
  symlinks    absolute, relative, chained, and pointing at a relocated tree (a stable link to a versioned plugin
              cache is how an installed CLI is reached);
  shebang     the entry point executed directly, with `python3` found through PATH (a `python3` that runs the
              interpreter of the test run is first on PATH), through a symlink, and by a relative path from the
              directory that holds the link;
  isolated    `python -I entry` (a scheduler may start it so; isolated mode puts neither the script directory nor the
              working directory on sys.path);
  read-only   a tree the program cannot write to (a plugin cache), with bytecode writing enabled, which must neither
              fail nor create files in the tree;
  decoys      a working directory that holds modules named like standard-library modules.

Every start has the same PATH (the shim directory first), because the fake model records
its environment and PATH is part of what is compared.

The relocated tree is the nearest ancestor of the entry point that has a plugin.json or .claude-plugin directory, or
WORKLOG_PLUGIN_ROOT, or else the directory of the entry point itself.
"""

import os
import stat
import sys

from test_diff_report import add_work, new_reports
from wl_acc_support import (AcceptanceCase, FRIDAYS, Launch, Step, copy_root, find_differences, plugin_cli, snapshot,
                            write_file)

LAST, NEXT = FRIDAYS["last"], FRIDAYS["next"]
BULLETS = "- A bullet written through the CLI\n"


def make_read_only(root):
    def without_write(path):
        os.chmod(path, os.stat(path).st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))

    for current, _directories, files in os.walk(root):
        for name in files:
            if not os.path.islink(os.path.join(current, name)):
                without_write(os.path.join(current, name))
    for current, _directories, _files in os.walk(root, topdown=False):
        without_write(current)


def mini_steps(w, env=None):
    """Every command that reads the work, so every part of the program runs."""
    return [
        Step("digest", "--json", name="digest", env=env),
        Step("weekly", name="weekly", env=env),
        Step("report", "--from", "2026-12-12", name="report of a range", env=env),
        Step("save", stdin=BULLETS, name="save", env=env),
    ]


class EntryPointLayout(AcceptanceCase):

    def scenario(self):
        w = self.world()
        add_work(w)
        shim = w.python_shim()
        reference = w.execute(Launch("plugin", [sys.executable, plugin_cli()], [shim]), mini_steps(w))
        for index in range(len(reference.steps)):
            self.assertEqual(reference.status(index), 0, reference.stderr(index))
        self.assertEqual(reference.model_calls(), 2)
        self.assertEqual(new_reports(reference.reports()),
                         ["2026-12-12--2026-12-21.md", f"{LAST}.md", f"{NEXT}.draft.md"])
        return w, reference, shim

    def check(self, w, reference, launch, name, env=None):
        candidate = w.execute(launch, mini_steps(w, env))
        if env:
            # With bytecode writing on, Apple's Python keeps its caches under $HOME/Library/Caches/com.apple.python
            # (an interpreter artifact: the program does not write there). Leave them out of the comparison.
            for path in [p for p in candidate.tree if p == "home/Library" or p.startswith("home/Library/Caches")]:
                del candidate.tree[path]
        if env:  # the variable under test is part of what the fake model records; drop that one line from both sides
            for outcome in (reference, candidate):
                for path, entry in outcome.tree.items():
                    if path.startswith("capture/call-") and path.endswith(".env"):
                        entry.content = "".join(line for line in entry.content.splitlines(True)
                                                if not line.startswith("PYTHONDONTWRITEBYTECODE="))
        for label, message in find_differences(reference, candidate):
            with self.subTest(variant=name, step=label):
                self.fail(message)
        return candidate

    def links(self, base, entry):
        """A directory of ways to reach `entry`: absolute, relative and chained symlinks."""
        directory = os.path.join(base, "links with space")
        os.makedirs(os.path.join(directory, "rel"))
        absolute = os.path.join(directory, "worklog")
        os.symlink(entry, absolute)
        relative = os.path.join(directory, "rel", "worklog")
        os.symlink(os.path.relpath(entry, os.path.dirname(relative)), relative)
        os.symlink(entry, os.path.join(directory, "first"))
        chain = os.path.join(directory, "chain")
        os.symlink("first", chain)
        return {"absolute": absolute, "relative": relative, "chain": chain, "dir": directory}

    def test_relocated_tree_symlinks_and_shebang_starts(self):
        w, reference, shim = self.scenario()
        entry = plugin_cli()
        moved, _root = copy_root(entry, os.path.join(w.base, "installed tree"))
        links = self.links(w.base, entry)
        moved_links = self.links(os.path.join(w.base, "moved"), moved)
        decoys = os.path.join(w.base, "decoys")
        for module in ("json", "argparse", "datetime", "typing", "subprocess", "re", "os"):
            write_file(os.path.join(decoys, module + ".py"), "raise RuntimeError('imported from the cwd')\n")

        def under_python(name, path, *flags, cwd=None):
            return Launch(name, [sys.executable] + list(flags) + [path], [shim], cwd=cwd)

        def direct(name, path, cwd=None):
            return Launch(name, [path], [shim], cwd=cwd)

        variants = [
            ("relocated tree", under_python("moved", moved)),
            ("absolute symlink", under_python("link", links["absolute"])),
            ("relative symlink", under_python("rel-link", links["relative"])),
            ("symlink chain", under_python("chain", links["chain"])),
            ("symlink to a relocated tree", under_python("moved-link", moved_links["absolute"])),
            ("relative symlink to a relocated tree", under_python("moved-rel", moved_links["relative"])),
            ("shebang, original path", direct("shebang", entry)),
            ("shebang through a symlink", direct("shebang-link", links["absolute"])),
            ("shebang through a chain", direct("shebang-chain", links["chain"])),
            ("shebang, relocated tree", direct("shebang-moved", moved)),
            ("shebang through a symlink to a relocated tree", direct("shebang-moved-link", moved_links["absolute"])),
            ("relative invocation ./worklog from the link directory",
             direct("dot-slash", "./worklog", cwd=links["dir"])),
            ("relative invocation python worklog from the link directory",
             under_python("py-relative", "worklog", cwd=links["dir"])),
            ("working directory is the filesystem root", under_python("root-cwd", entry, cwd="/")),
            ("decoy standard-library modules in the working directory",
             under_python("decoys", moved, cwd=decoys)),
            ("isolated interpreter, relocated tree (derived from the systemd precedent)",
             under_python("isolated", moved, "-I")),
            ("isolated interpreter through a symlink (derived from the systemd precedent)",
             under_python("isolated-link", moved_links["absolute"], "-I")),
        ]
        for name, launch in variants:
            self.check(w, reference, launch, name)

    def test_a_tree_that_cannot_be_written_to_works_and_stays_untouched(self):
        w, reference, shim = self.scenario()
        moved, root = copy_root(plugin_cli(), os.path.join(w.base, "read only tree"))
        make_read_only(root)
        self.addCleanup(lambda: [os.chmod(current, 0o700) for current, _d, _f in os.walk(root)])
        before = snapshot(root)
        # bytecode writing is switched on here (it is off everywhere else): a read-only cache must not break the run
        candidate = self.check(w, reference, Launch("read-only", [sys.executable, moved], [shim]), "read-only tree",
                               env={"PYTHONDONTWRITEBYTECODE": None})
        self.assertEqual(sorted(before), sorted(snapshot(root)), "the program created files in its own tree")
        self.assertEqual(candidate.status(0), 0)

    def test_help_and_a_bad_argument_behave_from_every_start(self):
        w = self.world(skill=False, model=False)
        entry = plugin_cli()
        moved, _root = copy_root(entry, os.path.join(w.base, "installed tree"))
        links = self.links(w.base, entry)
        for name, path in (("original", entry), ("relocated", moved), ("symlink", links["absolute"])):
            with self.subTest(variant=name):
                outcome = w.execute(Launch(name, [sys.executable, path]),
                                    [Step("--help", name="help"), Step("digest", "--from", "banana", name="bad date")])
                self.assertEqual(outcome.status(0), 0)
                self.assertTrue(outcome.stdout(0).startswith("usage: worklog"), outcome.stdout(0)[:200])
                self.assertNotIn("Traceback", outcome.stderr(0))
                self.assertEqual(outcome.status(1), 2)
                self.assertIn("banana", outcome.stderr(1))
                self.assertNotIn("Traceback", outcome.stderr(1))


if __name__ == "__main__":
    import unittest
    unittest.main()
