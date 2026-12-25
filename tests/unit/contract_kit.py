"""Shared helpers for the unit tests: a temporary home, fake programs, transcript lines and the modules under test.

Standard library only, Python 3.9 compatible, synthetic data only. There is no production code here. The tests reach
the modules under lib/worklog by name. The block NAMES OF THE CODE below holds the names that many tests share, so
a rename starts there. tests/README.md says how to run the tests.

A missing module or attribute makes the test FAIL with a message that names it. It never makes the test module fail
to import, so the test count stays the same.
"""

import importlib
import importlib.machinery
import importlib.util
import inspect
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

# Importing the modules under test must never leave __pycache__ directories inside the plugin.
sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.realpath(os.environ.get("WORKLOG_UT_REPO") or os.path.join(HERE, os.pardir, os.pardir))
ENTRY_PATH = os.path.join(REPO_ROOT, "scripts", "worklog")
LIB_DIR = os.path.join(REPO_ROOT, "lib")
PACKAGE_DIR = os.path.join(LIB_DIR, "worklog")

# ---- NAMES OF THE CODE -------------------------------------------------------------------------------------------
CORE_MODULE = "worklog.core"
CLAUDE_MODULE = "worklog.claude"
CLAUDE_CLASS = "ClaudeHarness"      # the Claude adapter class; built with no argument or one data-directory argument
RUN_MODEL = "run_model"             # core.run_model(harness, prompt) -> str, raises core.ReportError
REPORT_ERROR = "ReportError"
ENTRY_MODULE_NAME = "worklog_entry_under_test"  # never "worklog": that name belongs to the package in lib/
# -----------------------------------------------------------------------------------------------------------------

# The flags and the timeout of a model run with Claude: no tools, no MCP servers, no saved session, no questions.
MODEL_FLAGS = [
    "-p", "--output-format", "text", "--no-session-persistence", "--permission-prompts", "none",
    "--strict-mcp-config", "--tools", "",
]
MODEL_TIMEOUT_SECONDS = 900

SIGNAL_KINDS = frozenset([
    "command", "goal", "report_request", "prompt", "assistant_text", "tool_output", "file_edit", "subagent",
    "report_tool", "shell_command", "skip",
])
SIGNALS_WITHOUT_TEXT = frozenset(["subagent", "report_tool", "report_request"])
SIGNALS_WITH_ANY_TEXT = frozenset(["skip"])  # it carries no value, so its text is not pinned

# Characters beyond ASCII are built with chr() so that the source stays plain ASCII and nothing is invisible.
E_ACUTE = chr(0xE9)
CJK_TEXT = chr(0x4E2D) + chr(0x6587)
EMOJI = chr(0x1F600)
FULLWIDTH_AT = chr(0xFF20)
ZERO_WIDTH_SPACE = chr(0x200B)

STAMP = "2026-12-14T10:00:00.000Z"
CWD = "/work/demo"
BRANCH = "main"
ABSENT = object()  # a transcript field set to ABSENT is left out of the entry


def write_text(path, text):
    """Write UTF-8 text to path, creating the parent directories (fixture use only)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(text.encode("utf-8"))


def read_text(path):
    with open(path, "rb") as handle:
        return handle.read().decode("utf-8")


# ---- fake programs -----------------------------------------------------------------------------------------------

_FAKE_SOURCE = """#!%(python)s
import json
import os
import sys
import time

stdin_bytes = b"" if sys.stdin is None else sys.stdin.buffer.read()
call = {
    "argv": sys.argv[1:], "stdin": stdin_bytes.decode("utf-8", "replace"), "skip": os.environ.get("WORKLOG_SKIP"),
    "mark": os.environ.get("WORKLOG_P1_MARK"), "cwd": os.getcwd(),
}
with open(%(calls)r, "a", encoding="utf-8") as handle:
    handle.write(json.dumps(call) + "\\n")
time.sleep(%(sleep)r)
with open(%(stdout)r, "rb") as handle:
    sys.stdout.buffer.write(handle.read())
with open(%(stderr)r, "rb") as handle:
    sys.stderr.buffer.write(handle.read())
sys.exit(%(exit_code)d)
"""


class FakeProgram:
    """An executable stand-in that logs each call as one JSON line, prints canned output and exits as told."""

    def __init__(self, directory, name, stdout="", stderr="", exit_code=0, sleep=0):
        self.path = os.path.join(directory, name)
        self._calls_path = self.path + ".calls.jsonl"
        write_text(self.path + ".stdout", stdout)
        write_text(self.path + ".stderr", stderr)
        write_text(self.path, _FAKE_SOURCE % {
            "python": sys.executable, "calls": self._calls_path, "stdout": self.path + ".stdout",
            "stderr": self.path + ".stderr", "exit_code": exit_code, "sleep": sleep,
        })
        os.chmod(self.path, 0o755)

    def calls(self):
        """One dict per invocation: argv, stdin (decoded), skip (WORKLOG_SKIP), mark (WORKLOG_P1_MARK) and cwd."""
        if not os.path.exists(self._calls_path):
            return []
        return [json.loads(line) for line in read_text(self._calls_path).splitlines() if line.strip()]


# ---- transcript lines --------------------------------------------------------------------------------------------

def make_entry(kind, content=ABSENT, **fields):
    """One transcript object modelled on the Claude Code JSONL shape; a field set to ABSENT is left out.

    `content` becomes message.content unless it is ABSENT, which leaves out the whole message."""
    item = {"type": kind, "isSidechain": False, "timestamp": STAMP, "cwd": CWD, "gitBranch": BRANCH}
    if content is not ABSENT:
        item["message"] = {"role": kind, "content": content}
    item.update(fields)
    return {key: value for key, value in item.items() if value is not ABSENT}


def user(content, **fields):
    return make_entry("user", content, **fields)


def assistant(content, **fields):
    return make_entry("assistant", content, **fields)


def text_block(text):
    return {"type": "text", "text": text}


def tool_use(name, tool_input):
    """A tool_use content block; `tool_input` is used as given, so a test can pass a non-dict."""
    return {"type": "tool_use", "id": "toolu_0001", "name": name, "input": tool_input}


def tool_result(content):
    return {"type": "tool_result", "tool_use_id": "toolu_0001", "content": content}


def command_wrapper(name, args=""):
    """A typed slash command as Claude Code stores it: the command-message tag comes first. `args` None leaves out the
    command-args element, as Claude Code 2.1.358 does for a plugin command typed without arguments."""
    wrapper = "<command-message>%s</command-message>\n<command-name>/%s</command-name>" % (name, name)
    return wrapper if args is None else wrapper + "\n<command-args>%s</command-args>" % args


def jsonl(*items, final_newline=True):
    """A binary stream of transcript lines. A dict or list is dumped as JSON, bytes are written as they are."""
    chunks = [item if isinstance(item, bytes) else json.dumps(item).encode("utf-8") for item in items]
    data = b"\n".join(chunks)
    if final_newline and chunks:
        data += b"\n"
    return io.BytesIO(data)


def summary(entries):
    """Entries as plain tuples: (stamp, cwd, branch, [(kind, text), ...])."""
    return [(e.stamp, e.cwd, e.branch, [(s.kind, s.text) for s in e.signals]) for e in entries]


def load_entry_module(path):
    """Load the entry-point file as a module under a name that cannot clash with the `worklog` package."""
    loader = importlib.machinery.SourceFileLoader(ENTRY_MODULE_NAME, path)
    spec = importlib.util.spec_from_loader(ENTRY_MODULE_NAME, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


# ---- the test case ----------------------------------------------------------------------------------------------

class ContractCase(unittest.TestCase):
    """A temporary tree for HOME, CLAUDE_HOME and WORKLOG_HOME, an isolated environment and module loaders."""

    def setUp(self):
        super().setUp()
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="worklog-p1-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home = self.make_dir("home")
        self.claude_home = self.make_dir("claude-home")
        self.bin_dir = self.make_dir("bin")
        self.worklog_home = self.make_dir("data", "worklog")
        # No test may reach a real model: the variable names a tripwire, and a `claude` on PATH is one too.
        self.tripwire = FakeProgram(self.bin_dir, "tripwire-model", exit_code=97)
        self.path_tripwire = FakeProgram(self.bin_dir, "claude", exit_code=97)
        self._original_environ = dict(os.environ)
        self._env_patch = None
        self.addCleanup(self._stop_env)
        self.addCleanup(self._check_tripwires)
        self.use_env()

    def _check_tripwires(self):
        for tripwire in (self.tripwire, self.path_tripwire):
            self.assertEqual(tripwire.calls(), [], "a test reached the model tripwire %s" % tripwire.path)

    def _stop_env(self):
        if self._env_patch is not None:
            self._env_patch.stop()
            self._env_patch = None

    def make_dir(self, *parts):
        path = os.path.join(self.root, *parts)
        os.makedirs(path, exist_ok=True)
        return path

    def use_env(self, **overrides):
        """Replace os.environ for the rest of the test (a value of None removes the variable).

        Nothing is inherited that starts with WORKLOG_, CLAUDE, GIT_ or XDG_. HOME, CLAUDE_HOME and WORKLOG_HOME point
        into the temporary tree, WORKLOG_CLAUDE_BIN names the tripwire and a fake `claude` comes first on PATH."""
        self._stop_env()
        env = {
            key: value for key, value in self._original_environ.items()
            if not key.startswith(("WORKLOG_", "CLAUDE", "GIT_", "XDG_"))
        }
        env.update({
            "HOME": self.home, "CLAUDE_HOME": self.claude_home, "WORKLOG_HOME": self.worklog_home,
            "WORKLOG_CLAUDE_BIN": self.tripwire.path, "WORKLOG_NO_NOTIFY": "1", "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUTF8": "1", "PATH": self.bin_dir + os.pathsep + env.get("PATH", os.defpath),
        })
        env.update(overrides)
        env = {key: value for key, value in env.items() if value is not None}
        # `digest`, `save` and `report` look at ~/.local/bin/worklog. Without HOME, Python takes the account's own.
        if not os.path.realpath(env.get("HOME", "")).startswith(self.root + os.sep):
            self.fail("HOME must be a directory in the temporary tree, not %r" % env.get("HOME"))
        self._env_patch = mock.patch.dict(os.environ, env, clear=True)
        self._env_patch.start()

    # ---- the modules under test --------------------------------------------------------------------------------

    def module(self, name):
        """Import a module from <repo>/lib, failing (not erroring) when it is missing or does not import."""
        if LIB_DIR not in sys.path:
            sys.path.insert(0, LIB_DIR)
        try:
            return importlib.import_module(name)
        except Exception as error:  # any import-time problem is a contract failure, not a test error
            self.fail("cannot import %s from %s: %s: %s" % (name, LIB_DIR, type(error).__name__, error))

    def attribute(self, module, name):
        if not hasattr(module, name):
            self.fail("module %s has no attribute %s" % (module.__name__, name))
        return getattr(module, name)

    def core(self):
        return self.module(CORE_MODULE)

    def core_attr(self, name):
        return self.attribute(self.core(), name)

    def claude(self, data_dir=None):
        """A fresh Claude adapter, built after the environment for the test is set.

        The class may take no argument or one, the data directory with the config file: both are accepted, and the
        data directory is WORKLOG_HOME."""
        factory = self.attribute(self.module(CLAUDE_MODULE), CLAUDE_CLASS)
        try:
            parameters = inspect.signature(factory).parameters.values()
        except (TypeError, ValueError):
            parameters = []
        required = [
            p for p in parameters
            if p.default is p.empty and p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
        ]
        if len(required) > 1:
            self.fail("%s needs %d positional arguments; the kit builds it with none or one data directory"
                      % (CLAUDE_CLASS, len(required)))
        return factory(data_dir or self.worklog_home) if required else factory()

    def run_model(self, harness, prompt):
        """core.run_model(harness, prompt), assumed signature."""
        return self.core_attr(RUN_MODEL)(harness, prompt)

    # ---- the reader ----------------------------------------------------------------------------------------------

    def read_entries(self, *items, **options):
        """The Claude adapter's neutral entries for the given transcript lines (see jsonl)."""
        return list(self.claude().entries(jsonl(*items, **options)))

    def only_entry(self, *items):
        entries = self.read_entries(*items)
        self.assertEqual(len(entries), 1, "expected exactly one entry, got %r" % (entries,))
        return entries[0]

    def signals_of(self, *items):
        """The (kind, text) pairs of the single entry the given line gives."""
        return [(signal.kind, signal.text) for signal in self.only_entry(*items).signals]
