"""A closed world for the tests of `install`, `uninstall`, the saved model binary and the link refresh.

Safety: this machine has a real `systemctl` and a real user systemd. Each `World` is one temporary directory that holds
HOME, WORKLOG_HOME, XDG_CONFIG_HOME, TMPDIR and every PATH directory. The child's environment is written here from
nothing, so none of the caller's reaches it. The session bus addresses lead nowhere. The entry point runs through
`guarded_entry.py`, which stops it before it starts a program or changes a file outside that directory, and a stop
fails the test. The fake schedulers are shell scripts that use only builtins and /bin/cat.
"""

import concurrent.futures
import os
import plistlib
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from typing import NamedTuple

import contract_kit as kit

ENTRY = os.path.join("scripts", "worklog")  # the place of the entry point in a plugin
GUARDED_ENTRY = os.path.join(kit.HERE, "guarded_entry.py")
SCHEDULERS = ("launchd", "systemd", "cron")
PROGRAMS = {"launchd": "launchctl", "systemd": "systemctl", "cron": "crontab"}
PROBES = (("systemctl", "--user", "show-environment"), ("crontab", "-l"))  # the calls that change nothing
SYSTEM_PATH = ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]
LABEL = "local.worklog-weekly"
BEGIN, END = b"# BEGIN worklog-weekly", b"# END worklog-weekly"
OLD_BLOCK = BEGIN + b"\n0 0 * * * old job\n" + END + b"\n"
NODE_SCRIPT = "#!/usr/bin/env node\n"
PARALLEL_WORLDS = 6

_FAKE = """#!/bin/sh
{ printf '%%s\\037' "${LC_ALL-}" "$@"; printf '\\036'; } >> %(calls)s
case "$*" in
%(outcomes)s
esac
%(otherwise)s
"""
_CRONTAB = """if [ -h %(link)s ] && [ -f %(later)s ]; then /bin/mv %(later)s %(table)s; fi
case "$*" in
-l) if [ -h %(link)s ] && [ -f %(denied)s ]; then echo 'read error' >&2; exit 1; fi
if [ -f %(table)s ]; then exec /bin/cat %(table)s; fi; echo 'no crontab for demo' >&2; exit 1;;
-) exec /bin/cat > %(table)s;;
esac
exit 64"""
_MODEL = """#!/bin/sh
/bin/cat > /dev/null
echo called >> %s
echo '- Tidied the loader module'
"""


class Done(NamedTuple):
    status: int
    out: str
    err: str


class Outcome(NamedTuple):
    """What a fake scheduler does for one exact argument line, in place of succeeding silently."""

    status: int
    err: str = ""
    out: str = ""
    breaks: bool = False  # afterwards the program is still on PATH but cannot be started


_BREAK = """/bin/rm -f "$0"; echo '#!/no/such/interpreter' > "$0"; /bin/chmod 755 "$0"; """


def write_bytes(path, data, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)
    os.chmod(path, mode)
    return path


def read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def described(path):
    """What an entry is: (type, permission bits, content or link target)."""
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode):
        return "link", 0, os.readlink(path)
    if stat.S_ISDIR(info.st_mode):
        return "directory", stat.S_IMODE(info.st_mode), None
    try:
        return "file", stat.S_IMODE(info.st_mode), read_bytes(path)
    except PermissionError:
        return "file", stat.S_IMODE(info.st_mode), "unreadable"


class World:
    """One temporary machine. Names of its directories can be chosen, to put special characters in the job's values."""

    def __init__(self, home="home", data="data", model_dir="model"):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="worklog-p2-"))
        self.home, self.data, self.model_dir, self.python_dir, self.tools, self.xdg_config, self.state = (
            os.path.join(self.root, name) for name in (home, data, model_dir, "python", "tools", "config", "state"))
        for path in (self.home, self.model_dir, self.python_dir, self.tools, self.state, self.path("tmp")):
            os.makedirs(path)
        self.link = os.path.join(self.home, ".local", "bin", "worklog")
        self.plist = os.path.join(self.home, "Library", "LaunchAgents", LABEL + ".plist")
        self.service = os.path.join(self.xdg_config, "systemd", "user", "worklog-weekly.service")
        self.timer = os.path.join(self.xdg_config, "systemd", "user", "worklog-weekly.timer")
        self.config = os.path.join(self.data, "config.json")
        self.table = os.path.join(self.state, "crontab.table")
        # Both take effect once the link exists: after the checks of `install`, before its last look at the crontab.
        self.later_table = os.path.join(self.state, "crontab.later")  # an edit made meanwhile
        self.denied_later = os.path.join(self.state, "crontab.denied")  # `crontab -l` fails from then on
        self.model = write_bytes(os.path.join(self.model_dir, "claude"), NODE_SCRIPT.encode(), 0o755)
        write_bytes(os.path.join(self.python_dir, "python3"), b"#!/bin/sh\nexit 97\n", 0o755)
        self.env = {
            "HOME": self.home, "WORKLOG_HOME": self.data, "XDG_CONFIG_HOME": self.xdg_config,
            "TMPDIR": self.path("tmp"), "PATH": os.pathsep.join([self.python_dir, self.model_dir, self.tools]),
            "USER": "demo", "LOGNAME": "demo", "XDG_RUNTIME_DIR": self.path("no-runtime"),
            "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + self.path("no-bus"), "WORKLOG_NO_NOTIFY": "1",
            "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1",
        }

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def destroy(self):
        for parent, directories, _files in os.walk(self.root):
            for name in directories:
                path = os.path.join(parent, name)
                if not os.path.islink(path):
                    os.chmod(path, 0o700)
        shutil.rmtree(self.root, True)

    # ---- fake programs ---------------------------------------------------------------------------------------------

    def add_scheduler(self, scheduler, outcomes=None):
        """Put the fake program of a scheduler on PATH; `outcomes` maps an argument line to an Outcome."""
        name = PROGRAMS[scheduler]
        branches = [
            "%s) printf '%%s' %s; printf '%%s' %s >&2; %sexit %d;;" % (
                shlex.quote(line), shlex.quote(outcome.out), shlex.quote(outcome.err),
                _BREAK if outcome.breaks else "", outcome.status)
            for line, outcome in (outcomes or {}).items()]
        text = _FAKE % {
            "calls": shlex.quote(self.path("state", name + ".calls")),
            "outcomes": "\n".join(branches) or "'') ;;",
            "otherwise": _CRONTAB % {name: shlex.quote(path) for name, path in {
                "table": self.table, "later": self.later_table, "denied": self.denied_later, "link": self.link,
            }.items()} if scheduler == "cron" else "exit 0"}
        write_bytes(os.path.join(self.tools, name), text.encode(), 0o755)
        return self

    def add_model(self, path):
        """A model that reports; `model_calls(path)` counts its runs."""
        write_bytes(path, (_MODEL % shlex.quote(self._model_log(path))).encode(), 0o755)
        return path

    def _model_log(self, path):
        return self.path("state", re.sub(r"\W", "_", os.path.relpath(path, self.root)) + ".model")

    def model_calls(self, path):
        log = self._model_log(path)
        return len(read_bytes(log).splitlines()) if os.path.exists(log) else 0

    def calls(self, scheduler, with_locale=False):
        """The argument lists the scheduler's program got, each preceded by its LC_ALL when asked."""
        path = self.path("state", PROGRAMS[scheduler] + ".calls")
        if not os.path.exists(path):
            return []
        found = [call.split("\037")[:-1] for call in read_bytes(path).decode().split("\036")[:-1]]
        return found if with_locale else [call[1:] for call in found]

    def changing_calls(self):
        calls = [(PROGRAMS[name],) + tuple(call) for name in SCHEDULERS for call in self.calls(name)]
        return [call for call in calls if call not in PROBES]

    # ---- the program under test --------------------------------------------------------------------------------------

    def run(self, *args, stdin=b"", entry=kit.ENTRY_PATH, platform="linux", python=sys.executable, **changes):
        """Run the entry point in the fence; a keyword changes one variable, None removes it."""
        env = {key: value for key, value in dict(self.env, **changes).items() if value is not None}
        done = subprocess.run([python, "-B", GUARDED_ENTRY, self.root, platform, entry] + list(args),
                              input=stdin, capture_output=True, env=env, cwd=self.root, timeout=120)
        return Done(done.returncode, done.stdout.decode("utf-8"), done.stderr.decode("utf-8"))

    def violation(self):
        path = self.path("guard-violation")
        return read_bytes(path).decode() if os.path.exists(path) else ""

    def snapshot(self):
        """Every entry of the world but the fakes' own state, plus the crontab."""
        found = {"crontab": read_bytes(self.table) if os.path.exists(self.table) else None}
        for parent, directories, files in os.walk(self.root):
            if parent == self.root:
                directories.remove("state")
            for name in directories + files:
                path = os.path.join(parent, name)
                found[os.path.relpath(path, self.root)] = described(path)
        return found

    def holders(self, text):
        """The files, the crontab among them, whose content has the given bytes."""
        contents = {name: entry[2] if isinstance(entry, tuple) else entry for name, entry in self.snapshot().items()}
        return [name for name, content in contents.items() if isinstance(content, bytes) and text in content]

    def definitions(self):
        """The schedulers that have a definition now."""
        block = os.path.exists(self.table) and BEGIN in read_bytes(self.table)
        present = (os.path.exists(self.plist), os.path.exists(self.service) or os.path.exists(self.timer), block)
        return [name for name, is_there in zip(SCHEDULERS, present) if is_there]

    def copy_plugin(self, entry=ENTRY, directory=os.path.join("cache", "own")):
        """A copy of the plugin whose entry point has another place in it, such as sbin/worklog; returns that file."""
        plugin = self.path(directory)
        shutil.copytree(kit.LIB_DIR, os.path.join(plugin, "lib"), ignore=shutil.ignore_patterns("__pycache__"))
        return write_bytes(os.path.join(plugin, entry), read_bytes(kit.ENTRY_PATH), 0o755)

    def set_link(self, target):
        os.makedirs(os.path.dirname(self.link), exist_ok=True)
        os.symlink(target, self.link)

    def log_lines(self):
        path = os.path.join(self.data, "logs", "worklog.log")
        return read_bytes(path).decode().splitlines() if os.path.exists(path) else []

    def job(self, scheduler):
        """(command, environment) of the installed job as the scheduler would run it."""
        return {"launchd": launchd_job, "systemd": systemd_job, "cron": cron_job}[scheduler](self)


# ---- what the schedulers make of a definition -----------------------------------------------------------------------

_SYSTEMD_ESCAPES = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v", "\\": "\\", '"': '"',
                    "'": "'", "s": " "}
_SYSTEMD_TOKEN = re.compile(r"""\\x(?P<hex>[0-9a-fA-F]{2})|\\(?P<octal>[0-7]{3})|\\(?P<escape>.?)|(?P<plain>.)""")


def _systemd_character(token):
    if token.group("plain"):
        return token.group("plain")
    if token.group("hex"):
        return chr(int(token.group("hex"), 16))
    if token.group("octal"):
        return chr(int(token.group("octal"), 8))
    if token.group("escape") not in _SYSTEMD_ESCAPES:
        raise AssertionError("systemd knows no escape %r" % token.group())
    return _SYSTEMD_ESCAPES[token.group("escape")]


def systemd_words(text):
    """Split and unquote a unit-file value by the rules of systemd.syntax(7), "Quoting"."""
    words, current, quote = [], None, None
    for token in _SYSTEMD_TOKEN.finditer(text):
        plain = token.group("plain")
        if plain and plain == quote:
            quote = None
        elif plain and quote is None and plain in "\"'":
            quote, current = plain, current or ""
        elif plain and quote is None and plain in " \t":
            words, current = words + ([] if current is None else [current]), None
        else:
            current = (current or "") + _systemd_character(token)
    if quote is not None:
        raise AssertionError("unbalanced quote in %r" % text)
    return words + ([] if current is None else [current])


def without_specifiers(word):
    """`%%` is a percent sign; any other `%x` would be replaced by systemd, so it is an error here."""
    if re.search(r"%(?!%)", word.replace("%%", "")):
        raise AssertionError("systemd would expand a specifier in %r" % word)
    return word.replace("%%", "%")


def unit_values(path, key):
    lines = read_bytes(path).decode("utf-8").split("\n")
    return [line.split("=", 1)[1].strip() for line in lines if line.split("=", 1)[0].strip() == key and "=" in line]


def systemd_job(world):
    commands = unit_values(world.service, "ExecStart")
    if len(commands) != 1:
        raise AssertionError("expected one ExecStart, found %r" % commands)
    command = [without_specifiers(word) for word in systemd_words(commands[0])]
    words = [without_specifiers(word) for line in unit_values(world.service, "Environment")
             for word in systemd_words(line)]
    return command, dict(word.split("=", 1) for word in words)


def launchd_job(world):
    job = plistlib.loads(read_bytes(world.plist))
    return job["ProgramArguments"], job["EnvironmentVariables"]


def cron_block(table):
    found = re.findall(b"(?ms)^" + BEGIN + b"\n(.*?)^" + END + b"(?:\n|\\Z)", table)
    if len(found) != 1:
        raise AssertionError("expected one block, found %d in %r" % (len(found), table))
    return found[0]


def cron_shell_text(command, removes_backslash):
    """What cron gives sh. A backslash makes the next character literal, and the first other % ends the command.

    Some crons remove the backslash before a %, others leave it to sh."""
    text = ""
    for token in re.finditer(r"\\?.", command):
        if token.group() == "%":
            break
        text += "%" if removes_backslash and token.group() == "\\%" else token.group()
    return text


def cron_words(command):
    """The words sh sees, which must be the same under both kinds of cron."""
    found = []
    for removes_backslash in (True, False):
        text = cron_shell_text(command, removes_backslash)
        try:
            found.append(shlex.split(text))
        except ValueError as error:
            raise AssertionError("sh cannot read %r: %s" % (text, error))
    if found[0] != found[1]:
        raise AssertionError("the crons disagree about %r: %r" % (command, found))
    return found[0]


def cron_commands(world):
    """The words of the four commands of the block."""
    lines = cron_block(read_bytes(world.table)).decode("utf-8").split("\n")[:-1]
    return [cron_words(re.match(r"(?:@reboot|(?:\S+[ \t]+){4}\S+)[ \t]+(.*)$", line).group(1)) for line in lines]


def cron_job(world):
    """The one job all four lines run; the redirection must name the cron log."""
    jobs = cron_commands(world)
    if len(jobs) != 4 or any(job != jobs[0] for job in jobs):
        raise AssertionError("expected four lines with one command, found %r" % jobs)
    words = jobs[0]
    tail = [">>", os.path.join(world.data, "logs", "cron.log"), "2>&1"]
    if os.path.basename(words[0]) != "env" or words[-3:] != tail:
        raise AssertionError("expected env ... %r, found %r" % (tail, words))
    assignments = [word for word in words[1:-3] if re.match(r"[A-Z_]+=", word)]
    return words[1 + len(assignments):-3], dict(word.split("=", 1) for word in assignments)


# ---- the test case ------------------------------------------------------------------------------------------------

class SchedulingCase(unittest.TestCase):
    def world(self, **names):
        world = World(**names)
        self.addCleanup(world.destroy)
        self.addCleanup(self._check_fence, world)
        return world

    def _check_fence(self, world):
        self.assertEqual(world.violation(), "", "the program tried to leave its temporary directory")

    def table(self, cases, act):
        """Run `act(world, case)` for each named case in a world of its own, several at a time.

        Yields (name, world, case, result), so that the assertions run in this thread, inside a subTest."""
        worlds = [self.world() for _ in cases]
        with concurrent.futures.ThreadPoolExecutor(PARALLEL_WORLDS) as pool:
            results = list(pool.map(act, worlds, cases.values()))
        return zip(cases, worlds, cases.values(), results)

    def assert_ok(self, done):
        self.assertEqual(done.status, 0, done.err[-400:])

    def assert_refused(self, world, done, before, *mentions):
        """One `worklog: ...` line that holds each mention, status 1, nothing written and no scheduler changed."""
        self.assertEqual(done.status, 1, "not refused: %s" % (done.err or done.out)[-400:])
        self.assertRegex(done.err, r"\Aworklog: [^\n]+\n\Z")
        self.assertTrue(done.err[:-1].isprintable(), "unsafe to print: %r" % done.err)
        for mention in mentions:
            self.assertIn(mention, done.err)
        self.assertEqual(done.out, "")
        self.assertEqual(world.changing_calls(), [])
        self.assertEqual(world.snapshot(), before)

    def assert_reported(self, done, *mentions):
        """A failure of a part: status 1 and a `worklog: ...` line on stderr; no traceback."""
        self.assertEqual(done.status, 1, done.err[-400:])
        self.assertIn("worklog: ", done.err)
        self.assertNotIn("usage:", done.err)
        self.assertNotIn("Traceback", done.err)
        for mention in mentions:
            self.assertIn(mention, done.err)


needs_permissions = unittest.skipIf(os.geteuid() == 0, "root ignores permission bits")
