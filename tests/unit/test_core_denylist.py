"""The core names no harness, and every module parses as Python 3.9.

An AST scan covers the imports of `lib/worklog/core.py` and every string constant in it, docstrings included. The
matching rules:

- `claude` and `codex` match anywhere in a string constant, case-insensitively, and so do the distinctive tokens
  (`CLAUDE_HOME`, `.jsonl`, `isSidechain`, `<command-`, `/goal`, `-private-tmp-` and the rest, `@` and its stand-in).
- The tool names (`Edit`, `Write`, `Bash`, `Skill`, `Agent`, `Task`) and the bare model flag `-p` match only a whole
  string constant. As words inside prose they are ordinary English: the storage helper's docstring says "Write a 0600
  file". The long model flags (`--tools` and the like) match as substrings.
- A name in the code that contains `claude` or `codex` also counts.
"""

import ast
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract_kit as kit  # noqa: E402

HARNESS_MODULES = ("claude", "codex", "scheduling")  # the leaves of worklog.<leaf>

CASE_INSENSITIVE_WORDS = ("claude", "codex")
SUBSTRINGS = (
    "CLAUDE_HOME", "CODEX_HOME", ".jsonl",
    "isSidechain", "isMeta", "isCompactSummary", "gitBranch", "tool_use", "tool_result", "<command-",
    "/goal", "/weekly-report",
    "-private-tmp-", "--cache-",
    "--output-format", "--no-session-persistence", "--permission-prompts", "--strict-mcp-config", "--tools",
    "@", kit.FULLWIDTH_AT,  # the usual stand-in; the adapter's own is added at run time
)
WHOLE_CONSTANTS = ("Edit", "Write", "Bash", "Skill", "Agent", "Task", "-p")


def imported_leaves(tree):
    """Every module the code imports, as worklog-relative dotted names such as `claude` or `claude.helpers`.

    Covers `import worklog.claude`, `from worklog import claude`, `from . import claude` and `from .claude import x`."""
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = "." * node.level + (node.module or "")
            names.append(base)
            joiner = "" if not base or base.endswith(".") else "."
            names.extend(base + joiner + alias.name for alias in node.names)
    leaves = []
    for name in names:
        parts = name.lstrip(".").split(".")
        if parts[0] == "worklog":
            parts = parts[1:]
        leaves.append(".".join(part for part in parts if part))
    return leaves


def import_violations(tree):
    return ["imports worklog.%s" % leaf for leaf in imported_leaves(tree) if leaf.split(".")[0] in HARNESS_MODULES]


def string_violations(tree, stand_ins=()):
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        value, line = node.value, node.lineno
        for word in CASE_INSENSITIVE_WORDS:
            if word in value.lower():
                found.append("line %d: a string mentions %r" % (line, word))
        for token in SUBSTRINGS + tuple(stand_ins):
            if token in value:
                found.append("line %d: a string contains %r" % (line, token))
        if value in WHOLE_CONSTANTS:
            found.append("line %d: the string constant %r" % (line, value))
    return found


def name_violations(tree):
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            name = node.id
        elif isinstance(node, ast.Attribute):
            name = node.attr
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = node.name
        elif isinstance(node, ast.arg):
            name = node.arg
        elif isinstance(node, ast.keyword):
            name = node.arg or ""
        elif isinstance(node, ast.alias):
            name = node.asname or node.name
        else:
            continue
        for word in CASE_INSENSITIVE_WORDS:
            if word in name.lower():
                found.append("line %d: the name %r mentions %r" % (getattr(node, "lineno", 0), name, word))
    return found


def annotation_unions(source):
    """Line numbers of `X | Y` inside annotations, which fail when evaluated on Python 3.9."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            if any(alias.name == "annotations" for alias in node.names):
                return []
    annotations = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            annotations.append(node.returns)
        elif isinstance(node, (ast.arg, ast.AnnAssign)):
            annotations.append(node.annotation)
    lines = set()
    for annotation in annotations:
        if annotation is None:
            continue
        for inner in ast.walk(annotation):
            if isinstance(inner, ast.BinOp) and isinstance(inner.op, ast.BitOr):
                lines.add(inner.lineno)
    return sorted(lines)


class ScannerSelfTest(unittest.TestCase):
    """The scanner flags each banned form and leaves ordinary code alone, so a clean core means something."""

    def test_it_flags_every_import_form_of_a_harness_module(self):
        sources = (
            "import worklog.claude", "import worklog.codex as c", "from worklog import scheduling",
            "from worklog.claude import ClaudeHarness", "from . import claude", "from .codex import x",
            "from .scheduling import Job",
        )
        for source in sources:
            with self.subTest(source=source):
                self.assertTrue(import_violations(ast.parse(source)), "not flagged: %s" % source)

    def test_it_leaves_imports_of_the_standard_library_and_of_the_core_alone(self):
        for source in ("import os", "from typing import NamedTuple", "from . import core", "import worklog.core"):
            with self.subTest(source=source):
                self.assertEqual(import_violations(ast.parse(source)), [])

    def test_it_flags_each_banned_string_whatever_the_context(self):
        sources = (
            "x = 'Claude'", "x = 'run codex now'", "x = 'CLAUDE_HOME'", "x = 'a.jsonl'", "x = 'isSidechain'",
            "x = 'isMeta'", "x = 'isCompactSummary'", "x = 'gitBranch'", "x = 'tool_use'", "x = 'tool_result'",
            "x = '<command-name>'", "x = '/goal'", "x = '/weekly-report'", "x = '-private-tmp-'", "x = '--cache-'",
            "x = '--tools'", "x = '--output-format'", "x = 'a@b'", "x = '%s'" % kit.FULLWIDTH_AT, "x = 'Bash'",
            "x = 'Task'", "x = '-p'", "def f():\n    '''Talks to Claude Code.'''",
        )
        for source in sources:
            with self.subTest(source=source):
                self.assertTrue(string_violations(ast.parse(source)), "not flagged: %r" % source)

    def test_it_matches_tool_names_and_the_bare_flag_only_as_whole_constants(self):
        for source in ("x = 'Write a 0600 file'", "x = 'Edit the record in place'", "x = 'Task list'",
                       "x = 'a -p b'", "x = 'text'", "x = ''"):
            with self.subTest(source=source):
                self.assertEqual(string_violations(ast.parse(source)), [])

    def test_it_flags_a_name_that_mentions_a_harness(self):
        for source in ("def claude_home():\n    pass", "x = codex_root", "class ClaudeThing:\n    pass", "f(claude=1)"):
            with self.subTest(source=source):
                self.assertTrue(name_violations(ast.parse(source)), "not flagged: %r" % source)

    def test_it_leaves_ordinary_names_alone(self):
        self.assertEqual(name_violations(ast.parse("def window_closing(friday):\n    return friday")), [])

    def test_it_finds_runtime_type_unions_in_annotations_unless_they_are_deferred(self):
        self.assertEqual(annotation_unions("def f(x: int | None) -> str | None:\n    pass"), [1])
        self.assertEqual(annotation_unions("y: int | None = None"), [1])
        self.assertEqual(annotation_unions("from __future__ import annotations\ndef f(x: int | None):\n    pass"), [])
        self.assertEqual(annotation_unions("def f(x: 'int | None', y: int = 1 | 2):\n    pass"), [])


class CoreDenylistTest(kit.ContractCase):
    def core_tree(self):
        path = os.path.join(kit.PACKAGE_DIR, "core.py")
        if not os.path.isfile(path):
            self.fail("the core module is missing: %s" % path)
        return ast.parse(kit.read_text(path), filename=path)

    def adapter_stand_in(self):
        """Whatever the Claude adapter puts where an "@" was, when it can be asked."""
        try:
            return (self.claude().neutralize("@"),)
        except Exception:  # the adapter may be missing: the usual stand-in is banned anyway
            return ()

    def test_the_core_imports_no_harness_module(self):
        self.assertEqual(import_violations(self.core_tree()), [], "worklog.core imports a harness-specific module")

    def test_no_string_constant_of_the_core_holds_a_banned_token(self):
        violations = string_violations(self.core_tree(), self.adapter_stand_in())

        self.assertEqual(violations, [], "worklog.core names a harness or a harness field:\n  " + "\n  ".join(violations))

    def test_no_name_in_the_core_mentions_a_harness(self):
        violations = name_violations(self.core_tree())

        self.assertEqual(violations, [], "worklog.core names a harness:\n  " + "\n  ".join(violations))

    def test_importing_the_core_loads_no_harness_module(self):
        code = (
            "import json, sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import worklog.core\n"
            "print(json.dumps(sorted(n for n in sys.modules if n == 'worklog' or n.startswith('worklog.'))))\n"
        )
        done = subprocess.run([sys.executable, "-I", "-B", "-c", code, kit.LIB_DIR], capture_output=True, text=True,
                              timeout=60, env=dict(os.environ))
        if done.returncode != 0:
            self.fail("importing worklog.core failed: %s" % done.stderr.strip()[-400:])

        loaded = json.loads(done.stdout)

        self.assertEqual([name for name in loaded if name.split(".")[-1] in HARNESS_MODULES], [])


class PythonVersionTest(kit.ContractCase):
    def python_files(self):
        files = [kit.ENTRY_PATH]
        if os.path.isdir(kit.PACKAGE_DIR):
            files.extend(os.path.join(kit.PACKAGE_DIR, name) for name in sorted(os.listdir(kit.PACKAGE_DIR))
                         if name.endswith(".py"))
        return files

    def test_the_package_has_an_init_a_core_a_claude_adapter_and_a_scheduling_module(self):
        for name in ("__init__.py", "core.py", "claude.py", "scheduling.py"):
            with self.subTest(module=name):
                self.assertTrue(os.path.isfile(os.path.join(kit.PACKAGE_DIR, name)),
                                "missing %s" % os.path.join(kit.PACKAGE_DIR, name))

    def test_the_entry_point_and_every_module_parse_as_python_3_9(self):
        for path in self.python_files():
            with self.subTest(file=path):
                try:
                    ast.parse(kit.read_text(path), filename=path, feature_version=(3, 9))
                except (SyntaxError, ValueError) as error:
                    self.fail("not valid Python 3.9 source: %s" % error)

    def test_no_annotation_uses_a_runtime_type_union(self):
        for path in self.python_files():
            with self.subTest(file=path):
                self.assertEqual(annotation_unions(kit.read_text(path)), [],
                                 "`X | Y` in an annotation fails on Python 3.9 unless annotations are deferred")


if __name__ == "__main__":
    unittest.main()
