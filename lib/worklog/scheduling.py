"""Scheduling: `install` and `uninstall` for the weekly job, and the link ~/.local/bin/worklog that names the program.

The job runs `~/.local/bin/worklog weekly` at fixed times under launchd, a user systemd or cron. This module owns
everything about the schedulers, the link and the saved model binary. One small class per scheduler (`Launchd`,
`SystemdUser`, `Cron`) answers the same questions, so the commands never ask which one they have.

`install` first checks everything and only then writes: every refusal comes before the first change. It then writes
config.json, the logs directory, the link, the definition and finally calls the scheduler. `uninstall` removes every
definition that exists, whichever scheduler made it, and the link, and never touches data.

The entry point wires `COMMANDS` and `LINK_STEPS` into the core. Standard library only, Python 3.9 compatible.
"""

import abc
import contextlib
import functools
import json
import os
import platform
import plistlib
import pwd
import re
import shlex
import shutil
import subprocess
import sys
from typing import Callable, Dict, List, NamedTuple, Tuple

from worklog import core

# ---------------------------------------------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------------------------------------------

LABEL = "local.worklog-weekly"
UNIT_NAME = "worklog-weekly"
TIMER_UNIT = UNIT_NAME + ".timer"
BLOCK_BEGIN = b"# BEGIN worklog-weekly"
BLOCK_END = b"# END worklog-weekly"

SCHEDULER_CHOICES = ("auto", "launchd", "systemd", "cron")
SCHEDULER_TIMEOUT_SECONDS = 120
SYSTEM_PATH = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")
DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

# The names `claude.py` reads the saved model binary by; `install` writes them.
BINARY_VARIABLE = "WORKLOG_CLAUDE_BIN"
BINARY_CONFIG_KEY = "claude_bin"
BINARY_OPTION = "--claude-bin"
BINARY_PROGRAM = "claude"
HOME_VARIABLE = "CLAUDE_HOME"

SHELLS = frozenset(["sh", "bash", "zsh", "dash", "ksh", "mksh", "ash"])
MAX_INTERPRETER_LINE = 1024
ENV_SHORT_OPTIONS_WITH_VALUE = "uCP"
ENV_LONG_OPTIONS_WITH_VALUE = ("--unset", "--chdir")

ENTRY_LOCATION = os.path.join("scripts", "worklog")  # where the entry point sits inside the plugin
LINK_ENDING = os.sep + ENTRY_LOCATION
PLUGIN_MANIFEST = os.path.join(".claude-plugin", "plugin.json")
ORPHAN_MARKER = ".orphaned_at"
VERSION = re.compile(r"[0-9]+(?:\.[0-9]+)*")
CRON_LINE = re.compile(rb"[^\n]*\n|[^\n]+")

# What the program's earlier version left in a data directory: sessions/YYYY/MM/YYYY-MM-DD-<id>.json and reports.
RECORD_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}-.+\.json$")
YEAR_NAME = re.compile(r"^\d{4}$")
MONTH_NAME = re.compile(r"^\d{2}$")
REPORT_NAME = re.compile(r".*\.md$")


class Slot(NamedTuple):
    """A weekly time of the job in local time; Monday is 1."""

    weekday: int
    hour: int
    minute: int


SLOTS = (Slot(5, 17, 5), Slot(1, 9, 0), Slot(2, 9, 0))
SCHEDULE_LINE = ("schedule: Friday 17:05, Monday 09:00 and Tuesday 09:00, local time; "
                 "Monday and Tuesday report only if Friday's report is missing")


class SchedulingError(Exception):
    """A check refused the install, or a scheduler call or part failed; the message is the line to print."""


def printable(text):
    """The text with every character that is unsafe to print (controls, bytes that are not UTF-8) written as an
    escape, so that a path from the environment cannot disturb the terminal."""
    return "".join(character if character.isprintable() else repr(character)[1:-1] for character in text)


def refuse_characters(what, value, characters):
    """Raise SchedulingError, naming the value, when it holds a character that `what` cannot carry."""
    found = "".join(character for character in characters if character in value)
    if found:
        raise SchedulingError(f"{what} cannot carry {found!r}: {value}")


def report_line(message):
    print(printable(f"worklog: {message}"), file=sys.stderr)


@contextlib.contextmanager
def writing_in(directory):
    """Report an OSError of the writes inside as a failure that names the directory the user has to fix, not the
    temporary file the write used."""
    try:
        yield
    except OSError as error:
        raise SchedulingError(f"cannot write in {directory}: {error.strerror or type(error).__name__}")


# ---------------------------------------------------------------------------------------------------------------
# Values passed between the steps
# ---------------------------------------------------------------------------------------------------------------

class Job(NamedTuple):
    """The weekly job: the command a scheduler starts, its PATH and the data directory it works in."""

    command: Tuple[str, ...]
    path: str
    data: str

    @property
    def environment(self) -> Dict[str, str]:
        return {"PATH": self.path, "WORKLOG_HOME": self.data}

    @property
    def logs(self) -> str:
        return os.path.join(self.data, "logs")


def no_input():
    return b""


class Call(NamedTuple):
    """One call of a scheduler program by its bare name. `stdin` makes the input right before the call runs, so that
    it can be built from what is true then (it may raise SchedulingError, and the call is not made). A tolerated call
    may fail (an unload of a job that is not loaded)."""

    argv: Tuple[str, ...]
    stdin: Callable[[], bytes] = no_input
    tolerated: bool = False


class Definition(NamedTuple):
    """What installing a job writes (path, text) and the calls that follow once the files are in place."""

    files: Tuple[Tuple[str, str], ...]
    calls: Tuple[Call, ...]


class ModelBinary(NamedTuple):
    path: str
    source: str  # BINARY_OPTION, BINARY_VARIABLE or "PATH"


class Finished(NamedTuple):
    status: int
    out: bytes
    err: bytes


# ---------------------------------------------------------------------------------------------------------------
# Running the scheduler programs
# ---------------------------------------------------------------------------------------------------------------

def is_on_path(program):
    return shutil.which(program) is not None


def scheduler_environment():
    """The caller's environment with LC_ALL=C, so that messages read the same everywhere, and always with a PATH."""
    environment = dict(os.environ, LC_ALL="C")
    environment.setdefault("PATH", os.defpath)
    return environment


def run_program(argv, stdin=b""):
    """Run a program by its bare name, with no terminal input; raises SchedulingError when it cannot run at all."""
    try:
        done = subprocess.run(
            list(argv), input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=scheduler_environment(),
            timeout=SCHEDULER_TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SchedulingError(f"{' '.join(argv)} could not run: {core.one_line(error)}")
    return Finished(done.returncode, done.stdout, done.stderr)


def failure_text(argv, done):
    reason = core.failure_reason(done.err.decode("utf-8", errors="replace"), done.out.decode("utf-8", errors="replace"))
    return f"{' '.join(argv)} failed with status {done.status}" + (f": {reason}" if reason else "")


def run_call(call):
    """Run one call; a failure raises SchedulingError unless the call tolerates it."""
    done = run_program(call.argv, call.stdin())
    if done.status != 0 and not call.tolerated:
        raise SchedulingError(failure_text(call.argv, done))


class Report:
    """What `uninstall` did: what it removed and which parts failed. A part that fails does not stop the others."""

    def __init__(self):
        self.removed: List[str] = []
        self.problems: List[str] = []

    def call(self, call):
        """Run the call unless its program is missing (then the job cannot be loaded either); True when done."""
        if not is_on_path(call.argv[0]):
            return False
        try:
            run_call(call)
        except SchedulingError as error:
            self.fail(str(error))
            return False
        return True

    def remove_file(self, path):
        try:
            os.remove(path)
        except FileNotFoundError:
            return
        except OSError as error:
            self.fail(f"cannot remove {path}: {error.strerror or type(error).__name__}")
            return
        self.removed.append(path)

    def unload(self, unload, question):
        """Run the call that unloads the job. A failure counts only while `question` says the job is still loaded
        (it exits 0); a failed question, even one that cannot be asked, says it is not."""
        if not is_on_path(unload.argv[0]):
            return
        try:
            run_call(unload)
        except SchedulingError as error:
            if is_still_loaded(question):
                self.fail(str(error))

    def fail(self, message):
        self.problems.append(message)


def is_still_loaded(question):
    try:
        return run_program(question.argv).status == 0
    except SchedulingError:
        return False


# ---------------------------------------------------------------------------------------------------------------
# The user's crontab
# ---------------------------------------------------------------------------------------------------------------

class Crontab:
    """The crontab as lines of bytes (split at newlines only), with the worklog-weekly block found in it.

    Only a whole line equal to a marker is a marker. `blocks` holds the (first, last) line numbers of each complete
    block. The table is broken when a marker has no partner, a BEGIN lies inside a block or there is more than one
    block: it cannot be edited without guessing.
    """

    def __init__(self, table):
        self.lines = CRON_LINE.findall(table)
        self.blocks: List[Tuple[int, int]] = []
        self._opened = None
        self._is_damaged = False
        for number, line in enumerate(self.lines):
            self._mark(number, line.rstrip(b"\n"))

    @property
    def is_broken(self):
        return self._is_damaged or self._opened is not None or len(self.blocks) > 1

    def with_block(self, block):
        """The table with the block in place of the existing one, or after the last line (which gets a newline)."""
        lines = list(self.lines)
        if self.blocks:
            first, last = self.blocks[0]
            lines[first:last + 1] = [block]
            return b"".join(lines)
        if lines and not lines[-1].endswith(b"\n"):
            lines[-1] += b"\n"
        return b"".join(lines + [block])

    def without_block(self):
        first, last = self.blocks[0]
        return b"".join(self.lines[:first] + self.lines[last + 1:])

    def _mark(self, number, text):
        if text == BLOCK_BEGIN:
            self._begin(number)
        elif text == BLOCK_END:
            self._finish(number)

    def _begin(self, number):
        if self._opened is not None:
            self._is_damaged = True
            return
        self._opened = number

    def _finish(self, number):
        if self._opened is None:
            self._is_damaged = True
            return
        self.blocks.append((self._opened, number))
        self._opened = None


def table_with_block(block):
    """The crontab as it is now with the block in it; raises SchedulingError when it cannot be read or is broken."""
    crontab = read_crontab()
    if crontab.is_broken:
        raise SchedulingError(broken_block_text())
    return crontab.with_block(block)


def read_crontab():
    """The table `crontab -l` prints; a user without one has an empty table; any other failure raises."""
    argv = ("crontab", "-l")
    done = run_program(argv)
    if done.status == 0:
        return Crontab(done.out)
    if b"no crontab for" in done.err:
        return Crontab(b"")
    raise SchedulingError(failure_text(argv, done))


def single_quoted(text):
    return "'" + text.replace("'", "'\\''") + "'"


def cron_word(text):
    """A shell word for a crontab line: single-quoted, with each `%` written as `\\%` outside the quotes. Cron ends a
    command at a bare `%`, and sh removes that backslash too, so the word is right whether or not cron does."""
    return "\\%".join(single_quoted(part) for part in text.split("%"))


def cron_command(job):
    """The shell command of every crontab line: env sets the variables, the output goes to cron.log."""
    words = ["env"] + [cron_word(f"{name}={value}") for name, value in job.environment.items()]
    words += [cron_word(word) for word in job.command]
    words += [">>", cron_word(os.path.join(job.logs, "cron.log")), "2>&1"]
    return " ".join(words)


def cron_block(job):
    times = [f"{slot.minute} {slot.hour} * * {slot.weekday}" for slot in SLOTS] + ["@reboot"]
    lines = [BLOCK_BEGIN.decode()] + [f"{time} {cron_command(job)}" for time in times] + [BLOCK_END.decode()]
    return ("\n".join(lines) + "\n").encode("utf-8")


# ---------------------------------------------------------------------------------------------------------------
# The schedulers
# ---------------------------------------------------------------------------------------------------------------

def write_definition_file(path, text):
    """Write the file atomically. Its directory is made the ordinary way, and an existing one keeps its mode."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    core.write_atomic(path, text)


def login_name():
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        raise SchedulingError(f"user {os.getuid()} has no entry in the password database")


class Scheduler(abc.ABC):
    """What `install` and `uninstall` need from a scheduler. `program` is called by its bare name through PATH."""

    name = ""
    program = ""

    def is_usable(self):
        """True when `auto` may choose this scheduler."""
        return is_on_path(self.program)

    @abc.abstractmethod
    def has_definition(self) -> bool:
        """True when a definition of the weekly job exists."""

    def refuse_unsupported_values(self, job: Job) -> None:
        """Raise SchedulingError for a value of the job this scheduler cannot carry; the default carries any."""

    @abc.abstractmethod
    def definition_paths(self) -> Tuple[str, ...]:
        """The files of the definition; none for a scheduler that keeps it in a table."""

    @abc.abstractmethod
    def definition_text(self) -> str:
        """Where the definition is, for people."""

    @abc.abstractmethod
    def prepare_install(self, job: Job) -> Definition:
        """Everything the install needs, changing nothing; raises SchedulingError for a job it cannot write."""

    @abc.abstractmethod
    def remove(self, report: Report) -> None:
        """Unload and remove the definition if it exists; failures go to the report."""


class Launchd(Scheduler):
    name = "launchd"
    program = "launchctl"

    def __init__(self, home):
        self.home = home
        self.plist = os.path.join(home, "Library", "LaunchAgents", LABEL + ".plist")
        self.domain = f"gui/{os.getuid()}"
        self.unload = Call((self.program, "bootout", f"{self.domain}/{LABEL}"))
        self.is_loaded = Call((self.program, "print", f"{self.domain}/{LABEL}"))

    def has_definition(self):
        return os.path.lexists(self.plist)

    def definition_paths(self):
        return (self.plist,)

    def definition_text(self):
        return self.plist

    def prepare_install(self, job):
        load = Call((self.program, "bootstrap", self.domain, self.plist))
        return Definition(((self.plist, self._plist_text(job)),), (self.unload._replace(tolerated=True), load))

    def remove(self, report):
        if not self.has_definition():
            return
        report.unload(self.unload, self.is_loaded)
        report.remove_file(self.plist)

    def _plist_text(self, job):
        login = login_name()
        document = {
            "Label": LABEL,
            "ProgramArguments": list(job.command),
            "StartCalendarInterval": [{"Weekday": slot.weekday, "Hour": slot.hour, "Minute": slot.minute}
                                      for slot in SLOTS],
            "RunAtLoad": True,
            "EnvironmentVariables": dict(job.environment, HOME=self.home, USER=login, LOGNAME=login),
            "StandardOutPath": os.path.join(job.logs, "launchd.out.log"),
            "StandardErrorPath": os.path.join(job.logs, "launchd.err.log"),
        }
        return plistlib.dumps(document).decode("utf-8")


class SystemdUser(Scheduler):
    name = "systemd"
    program = "systemctl"

    def __init__(self, home):
        configured = os.environ.get("XDG_CONFIG_HOME", "")
        config_home = configured if os.path.isabs(configured) else os.path.join(home, ".config")
        directory = os.path.join(config_home, "systemd", "user")
        self.service = os.path.join(directory, UNIT_NAME + ".service")
        self.timer = os.path.join(directory, TIMER_UNIT)

    def refuse_unsupported_values(self, job):
        refuse_characters("the program of a systemd unit", job.command[0], "\"'\\")

    def is_usable(self):
        """True when systemctl is there and a user systemd answers."""
        if not is_on_path(self.program):
            return False
        try:
            return run_program((self.program, "--user", "show-environment")).status == 0
        except SchedulingError:
            return False

    def has_definition(self):
        return os.path.lexists(self.service) or os.path.lexists(self.timer)

    def definition_paths(self):
        return (self.service, self.timer)

    def definition_text(self):
        return f"{self.service} and {self.timer}"

    def prepare_install(self, job):
        files = ((self.service, self._service_text(job)), (self.timer, self._timer_text()))
        calls = (Call((self.program, "--user", "daemon-reload")),
                 Call((self.program, "--user", "enable", "--now", TIMER_UNIT)))
        return Definition(files, calls)

    def remove(self, report):
        if not self.has_definition():
            return
        report.unload(Call((self.program, "--user", "disable", "--now", TIMER_UNIT)),
                      Call((self.program, "--user", "is-active", TIMER_UNIT)))
        report.remove_file(self.service)
        report.remove_file(self.timer)
        report.call(Call((self.program, "--user", "daemon-reload")))

    def _service_text(self, job):
        program = job.command[0]
        lines = ["[Unit]", "Description=Weekly work report", "", "[Service]", "Type=oneshot"]
        lines += [f"Environment={unit_assignment(name, value)}" for name, value in job.environment.items()]
        lines.append("ExecStart=" + " ".join(['"' + program.replace("%", "%%") + '"'] + list(job.command[1:])))
        return "\n".join(lines) + "\n"

    def _timer_text(self):
        times = [f"OnCalendar={DAY_NAMES[slot.weekday - 1]} *-*-* {slot.hour:02d}:{slot.minute:02d}:00"
                 for slot in SLOTS]
        lines = ["[Unit]", "Description=Weekly work report schedule", "", "[Timer]"] + times
        return "\n".join(lines + ["Persistent=true", "", "[Install]", "WantedBy=timers.target"]) + "\n"


def unit_assignment(name, value):
    """`NAME=value` as one double-quoted word of a unit file: backslashes and quotes escaped, `%` doubled."""
    text = f"{name}={value}".replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return '"' + text + '"'


class Cron(Scheduler):
    name = "cron"
    program = "crontab"

    def has_definition(self):
        """True for a complete block; a table that cannot be read or that has a broken block does not count."""
        if not is_on_path(self.program):
            return False
        try:
            return bool(read_crontab().blocks)
        except SchedulingError:
            return False

    def definition_paths(self):
        return ()

    def definition_text(self):
        return f"the {UNIT_NAME} block of your crontab"

    def refuse_unsupported_values(self, job):
        """A backslash escapes the next character for cron, and an `=` in the program makes `env` take it for a
        variable."""
        for value in (job.command[0], job.path, job.data):
            refuse_characters("a crontab line", value, "\\")
        refuse_characters("a crontab line (env would take it for a variable)", job.command[0], "=")

    def prepare_install(self, job):
        block = cron_block(job)
        table_with_block(block)  # the check: a table that cannot be read or is broken refuses the install
        return Definition((), (Call((self.program, "-"), stdin=functools.partial(table_with_block, block)),))

    def remove(self, report):
        if not is_on_path(self.program):
            return
        try:
            crontab = read_crontab()
        except SchedulingError as error:
            report.fail(str(error))
            return
        if crontab.is_broken:
            report.fail(broken_block_text())
        elif crontab.blocks:
            self._remove_block(report, crontab)

    def _remove_block(self, report, crontab):
        rewrite = Call((self.program, "-"), stdin=functools.partial(bytes, crontab.without_block()))
        if report.call(rewrite):
            report.removed.append(self.definition_text())


def broken_block_text():
    return (f"your crontab has a broken {UNIT_NAME} block (a BEGIN or END line without its partner, or more than one "
            "block); worklog leaves the crontab alone, so fix the lines by hand")


def make_schedulers(home):
    """The three schedulers by name, in the order uninstall visits them."""
    return {scheduler.name: scheduler for scheduler in (Launchd(home), SystemdUser(home), Cron())}


# ---------------------------------------------------------------------------------------------------------------
# The model binary
# ---------------------------------------------------------------------------------------------------------------

def is_executable_file(path):
    return os.path.isfile(path) and os.access(path, os.X_OK)


def interpreter_line(path):
    """The text after `#!` on the first line of the file, or None when there is none or the file cannot be read."""
    try:
        with open(path, "rb") as stream:
            first = stream.readline(MAX_INTERPRETER_LINE)
    except OSError:
        return None
    if not first.startswith(b"#!"):
        return None
    return first[2:].decode("utf-8", errors="replace").strip()


def split_string(text):
    """The words of an `env -S` argument; quotes group words, and a broken quote falls back to plain splitting."""
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def words_after_long_option(option, rest):
    name, has_value, value = option.partition("=")
    if name == "--split-string":
        return split_string(" ".join([value] + rest))
    if name in ENV_LONG_OPTIONS_WITH_VALUE and not has_value:
        return rest[1:]
    return rest


def words_after_option(option, rest):
    """The words left after one `env` option and the value it takes. `-S` takes the rest of the line and splits it."""
    if option.startswith("--"):
        return words_after_long_option(option, rest)
    letters = option[1:]
    index = next((place for place, letter in enumerate(letters) if letter in "S" + ENV_SHORT_OPTIONS_WITH_VALUE), None)
    if index is None:
        return rest
    attached = letters[index + 1:]
    if letters[index] == "S":
        return split_string(" ".join([attached] + rest))
    return rest if attached else rest[1:]


def env_program(words):
    """The program `env` runs: the first word that is no option, no option value and no NAME=value assignment."""
    words = list(words)
    while words:
        word = words.pop(0)
        if word == "--":
            return words[0] if words else None
        if word.startswith("-") and len(word) > 1:
            words = words_after_option(word, words)
        elif "=" not in word:
            return word
    return None


def script_program(line):
    """The program an interpreter line makes the script run: the interpreter, or the program `env` is told to run."""
    words = line.split(None, 1) if line else []
    if not words:
        return None
    if os.path.basename(words[0]) != "env":
        return words[0]
    return env_program(words[1].split() if len(words) > 1 else [])


def is_shell_script(path):
    program = script_program(interpreter_line(path))
    return program is not None and os.path.basename(program) in SHELLS


def explicit_binary(text, source):
    path = os.path.abspath(os.path.expanduser(text))
    if not is_executable_file(path):
        raise SchedulingError(f"the model binary {path} (from {source}) is not an executable file")
    return ModelBinary(path, source)


def binary_on_path():
    found = shutil.which(BINARY_PROGRAM)
    if found is None:
        raise SchedulingError(f"no {BINARY_PROGRAM} program is on PATH; name one with {BINARY_OPTION}")
    path = os.path.abspath(found)
    if is_shell_script(path):
        raise SchedulingError(f"{path}, found on PATH, is a shell script, which the scheduled job should not run; "
                              f"name the real program with {BINARY_OPTION}")
    return ModelBinary(path, "PATH")


def find_model_binary(option):
    """The model binary: the option, else the variable, else the first one on PATH. An explicit choice is never
    replaced by another when it is unusable."""
    if option is not None:
        return explicit_binary(option, BINARY_OPTION)
    variable = os.environ.get(BINARY_VARIABLE)
    if variable:
        return explicit_binary(variable, BINARY_VARIABLE)
    return binary_on_path()


# ---------------------------------------------------------------------------------------------------------------
# The link
# ---------------------------------------------------------------------------------------------------------------

def user_home():
    return os.path.abspath(os.path.expanduser("~"))


def link_path(home):
    return os.path.join(home, ".local", "bin", "worklog")


def link_target(link):
    """Where the symlink points as a normalized path; a relative target is read from the link's directory."""
    return os.path.normpath(os.path.join(os.path.dirname(link), os.readlink(link)))


def is_worklog_link(path):
    return os.path.islink(path) and link_target(path).endswith(LINK_ENDING)


def point_link(link, target):
    """Make `link` a symlink to `target`; a symlink made beside it replaces what is there in one rename."""
    temporary = f"{link}.{os.getpid()}.tmp"
    core.remove_quietly(temporary)
    try:
        os.symlink(target, temporary)
        os.replace(temporary, link)
    except BaseException:
        core.remove_quietly(temporary)
        raise


def version_text(plugin_root):
    """The `version` of the plugin manifest; None when it is missing or is not dotted numbers."""
    try:
        with open(os.path.join(plugin_root, PLUGIN_MANIFEST), encoding="utf-8") as stream:
            manifest = json.load(stream)
    except (OSError, ValueError):
        return None
    text = manifest.get("version") if isinstance(manifest, dict) else None
    return text if isinstance(text, str) and VERSION.fullmatch(text) is not None else None


def version_numbers(plugin_root):
    """The version of the plugin as a tuple of numbers; None when it has none."""
    text = version_text(plugin_root)
    return tuple(int(part) for part in text.split(".")) if text else None


def plugin_root(entry_point):
    return os.path.dirname(os.path.dirname(os.path.realpath(entry_point)))


def padded(version, width):
    return version + (0,) * (width - len(version))


def is_newer(own, other):
    """True when version `own` is higher than `other`; they compare after padding with zeros, so 1.2 equals 1.2.0."""
    width = max(len(own), len(other))
    return padded(own, width) > padded(other, width)


def link_is_outdated(link, own_entry):
    """True when the link's target is missing, or its plugin has a lower version than the one that is running.

    When either version is unknown, an existing target is left alone."""
    if not os.path.exists(link):
        return True
    target_version = version_numbers(plugin_root(link))
    own_version = version_numbers(plugin_root(own_entry))
    return target_version is not None and own_version is not None and is_newer(own_version, target_version)


def refresh_stale_link(entry_path):
    """The step before `digest`, `report` and `save`: point ~/.local/bin/worklog at this entry point when its target is
    gone or older.

    It never creates the link and never touches anything but a symlink to a `scripts/worklog`. Logs one line when it moves
    the link; a failure raises, and the core logs it."""
    link = link_path(user_home())
    own = os.path.realpath(entry_path)
    if not own.endswith(LINK_ENDING) or not is_worklog_link(link) or not link_is_outdated(link, own):
        return
    point_link(link, own)
    core.log(f"moved the link {link} to {own}")


def is_version_directory(path):
    """A real directory of the plugin cache that is named for the version in its manifest."""
    return os.path.isdir(path) and not os.path.islink(path) and version_text(path) == os.path.basename(path)


def is_usable_entry(version_dir):
    """The `scripts/worklog` of a version directory is an executable regular file, and the version is not marked as
    orphaned."""
    entry = os.path.join(version_dir, ENTRY_LOCATION)
    return (is_executable_file(entry) and not os.path.islink(entry)
            and not os.path.lexists(os.path.join(version_dir, ORPHAN_MARKER)))


def newest_sibling_entry(own_root):
    """The `scripts/worklog` of the highest version beside the plugin that is higher than its own, or None."""
    own_version = version_numbers(own_root)
    parent = os.path.dirname(own_root)
    siblings = [os.path.join(parent, name) for name in os.listdir(parent)]
    newer = [path for path in siblings if is_version_directory(path) and is_usable_entry(path)
             and is_newer(version_numbers(path), own_version)]
    if not newer:
        return None
    return os.path.join(max(newer, key=version_numbers), ENTRY_LOCATION)


def is_in_plugin_cache(own_root):
    """The plugin sits in `<plugin name>/<version>/`, and its directory is named for its own version."""
    return (os.path.basename(os.path.dirname(own_root)) == core.PLUGIN_NAME
            and version_text(own_root) == os.path.basename(own_root))


def follow_newer_version(entry_path):
    """The step before every scheduled run: point ~/.local/bin/worklog at the highest newer version beside this one in
    the plugin cache. The next run then starts from it.

    It acts only for a copy that sits in the cache and a link that already names a version there, and touches only a
    symlink to a `scripts/worklog`. Logs one line when it moves the link; a failure raises, and the core logs it."""
    link = link_path(user_home())
    own = os.path.realpath(entry_path)
    own_root = plugin_root(own)
    if not own.endswith(LINK_ENDING) or not is_in_plugin_cache(own_root) or not is_worklog_link(link):
        return
    if not os.path.realpath(link).startswith(os.path.dirname(own_root) + os.sep):
        return
    newer = newest_sibling_entry(own_root)
    if newer is not None and os.path.realpath(link) != newer:
        point_link(link, newer)
        core.log(f"moved the link {link} to {newer}")


LINK_STEPS = core.LinkSteps(for_request=refresh_stale_link, for_job=follow_newer_version)


# ---------------------------------------------------------------------------------------------------------------
# install: the checks
# ---------------------------------------------------------------------------------------------------------------

class InstallPlan(NamedTuple):
    """Everything `install` has checked and will write. Making it changes nothing."""

    scheduler: Scheduler
    model: ModelBinary
    job: Job
    definition: Definition
    config: dict
    link: str
    entry: str  # the real path of the entry point the link will name


def automatic_scheduler(schedulers):
    """launchd on Darwin; elsewhere a user systemd that answers, else cron."""
    names = ("launchd",) if platform.system() == "Darwin" else ("systemd", "cron")
    usable = next((schedulers[name] for name in names if schedulers[name].is_usable()), None)
    if usable is None:
        needed = "launchctl" if names == ("launchd",) else "a user systemd (systemctl --user) or crontab"
        raise SchedulingError(f"no scheduler is usable here: it needs {needed} on PATH")
    return usable


def choose_scheduler(wanted, schedulers):
    if wanted == "auto":
        return automatic_scheduler(schedulers)
    scheduler = schedulers[wanted]
    if not is_on_path(scheduler.program):
        raise SchedulingError(f"--scheduler {wanted} needs {scheduler.program}, which is not on PATH")
    return scheduler


def refuse_other_schedulers(chosen, schedulers):
    """There is never more than one job: another scheduler's definition has to be uninstalled first."""
    for other in schedulers.values():
        if other is not chosen and other.has_definition():
            raise SchedulingError(f"{other.name} already runs the weekly job ({other.definition_text()}); "
                                  "run `worklog uninstall` first")


def refuse_claude_home_without_skill():
    if not os.environ.get(HOME_VARIABLE):
        return
    skill = os.path.join(core.expanded_path(HOME_VARIABLE, "~/.claude"), "skills", core.SKILL_NAME, "SKILL.md")
    if not os.path.isfile(skill):
        raise SchedulingError(f"{HOME_VARIABLE} is set, but {skill} does not exist")


def refuse_foreign_entry(entry):
    """The link must name an entry point that `uninstall` and the refresh will recognize as one."""
    if not entry.endswith(LINK_ENDING):
        raise SchedulingError(f"{entry} is not a scripts/worklog entry point, so a link to it would not be recognized")


def refuse_foreign_link(link):
    if os.path.lexists(link) and not is_worklog_link(link):
        raise SchedulingError(f"{link} exists and is not a symlink to a scripts/worklog entry point; move it away first")


def python_directory():
    """The directory python3 is found in on PATH, as found, else the one of the running interpreter."""
    found = shutil.which("python3") or sys.executable
    return os.path.dirname(os.path.abspath(found))


def build_job(home, model):
    directories = [python_directory(), os.path.dirname(model.path)] + list(SYSTEM_PATH)
    for directory in directories:
        if ":" in directory:
            raise SchedulingError(f"{directory} has a colon, which cannot be written into a PATH")
    path = os.pathsep.join(dict.fromkeys(directories))
    return Job((link_path(home), "weekly"), path, core.worklog_home())


def unwritable_reason(value):
    """Why the value cannot be quoted safely into a definition, or None: a newline, another control character
    (below 32, and 127) or bytes that are not valid UTF-8."""
    if "\n" in value:
        return "a newline"
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        return "a control character"
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return "bytes that are not valid UTF-8"
    return None


def refuse_unwritable_values(job, definition_paths):
    for value in job.command + (job.path, job.data) + tuple(definition_paths):
        reason = unwritable_reason(value)
        if reason:
            raise SchedulingError(f"{value} has {reason}, which cannot be written into the job")


def holds_earlier_data(data_directory):
    """True when the directory holds reports, or session files that an earlier version of the program wrote."""
    sessions = os.path.join(data_directory, "sessions")
    years = core.subdirectories(sessions, YEAR_NAME)
    months = (month for year in years for month in core.subdirectories(year, MONTH_NAME))
    has_records = any(core.regular_files(month, RECORD_NAME) for month in months)
    return has_records or bool(core.regular_files(os.path.join(data_directory, "reports"), REPORT_NAME))


def other_data_warning(home, data):
    """A warning line when the default data directory holds reports or earlier session files and the job will use
    another one."""
    default = os.path.join(home, ".local", "share", "worklog")
    if os.path.realpath(default) == os.path.realpath(data) or not holds_earlier_data(default):
        return None
    return f"warning: {default} holds reports or session files, but the job uses {data}, which does not include them"


def plan_install(arguments, entry_path):
    """Check everything and return what to write. Raises SchedulingError or core.ConfigError for a refusal."""
    home = user_home()
    entry = os.path.realpath(entry_path)
    config = core.read_config()
    core.saved_text(config, BINARY_CONFIG_KEY)  # a damaged value is refused, though the new one replaces it
    schedulers = make_schedulers(home)
    scheduler = choose_scheduler(arguments.scheduler, schedulers)
    refuse_other_schedulers(scheduler, schedulers)
    refuse_claude_home_without_skill()
    model = find_model_binary(arguments.claude_bin)
    refuse_foreign_entry(entry)
    refuse_foreign_link(link_path(home))
    job = build_job(home, model)
    refuse_unwritable_values(job, scheduler.definition_paths())
    scheduler.refuse_unsupported_values(job)
    definition = scheduler.prepare_install(job)
    config[BINARY_CONFIG_KEY] = model.path
    return InstallPlan(scheduler, model, job, definition, config, job.command[0], entry)


# ---------------------------------------------------------------------------------------------------------------
# install: the changes
# ---------------------------------------------------------------------------------------------------------------

def carry_out(plan):
    """Write config.json, the logs directory, the link and the definition, then call the scheduler."""
    with writing_in(plan.job.data):
        core.write_atomic(core.config_path(), json.dumps(plan.config, indent=2) + "\n")
    with writing_in(plan.job.logs):
        core.make_private_dir(plan.job.logs)
    with writing_in(os.path.dirname(plan.link)):
        os.makedirs(os.path.dirname(plan.link), exist_ok=True)
        point_link(plan.link, plan.entry)
    for path, text in plan.definition.files:
        with writing_in(os.path.dirname(path)):
            write_definition_file(path, text)
    for call in plan.definition.calls:
        run_call(call)


def print_summary(plan):
    lines = [f"scheduler: {plan.scheduler.name}, definition: {plan.scheduler.definition_text()}",
             f"link: {plan.link} -> {plan.entry}", f"data directory: {plan.job.data}",
             f"config: {core.config_path()}",
             f"model binary: {plan.model.path} (from {plan.model.source})", SCHEDULE_LINE]
    for line in lines:
        print(printable(line))


def command_install(args, runtime):
    try:
        plan = plan_install(args, runtime.entry_path)
        warning = other_data_warning(user_home(), plan.job.data)
        if warning:
            report_line(warning)
        carry_out(plan)
    except (SchedulingError, core.ConfigError) as error:
        report_line(error)
        return 1
    except OSError as error:  # a read while planning; the writes name their directory themselves
        report_line(f"{error.strerror or type(error).__name__}" + (f": {error.filename}" if error.filename else ""))
        return 1
    print_summary(plan)
    return 0


def command_uninstall(args, runtime):
    """Remove every definition that exists and the link; a part that fails is reported and the others still run."""
    home = user_home()
    report = Report()
    for scheduler in make_schedulers(home).values():
        scheduler.remove(report)
    link = link_path(home)
    if is_worklog_link(link):
        report.remove_file(link)
    for removed in report.removed:
        print(printable(f"removed {removed}"))
    print(printable(f"data directory (kept): {core.worklog_home()}"))
    for problem in report.problems:
        report_line(problem)
    return 1 if report.problems else 0


def add_install_options(parser):
    parser.add_argument("--scheduler", choices=SCHEDULER_CHOICES, default="auto",
                        help="launchd, systemd (a user systemd) or cron (default: auto, launchd on macOS, else "
                             "systemd when it runs, else cron)")
    parser.add_argument(BINARY_OPTION, metavar="PATH",
                        help="the model program the job runs (default: WORKLOG_CLAUDE_BIN, else claude on PATH)")


def add_no_options(parser):
    """`uninstall` takes no options."""


COMMANDS = (
    core.Command("install", "set up the weekly job and the ~/.local/bin/worklog link", add_install_options,
                 command_install),
    core.Command("uninstall", "remove the weekly job and the link; the data stays", add_no_options, command_uninstall),
)
