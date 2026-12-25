"""Fakes, readers and expected values for the scheduling tests (`install`, `uninstall` and the installed job).

`Machine` is a world with fake `launchctl`, `systemctl` and `crontab` programs. The fakes share one numbered log in
<run>/sched, so the order of calls across programs is visible, and they keep just enough state to behave like the real
ones: a job that is not loaded cannot be booted out, a loaded one cannot be bootstrapped again, and `crontab -l`
without a table exits 1 with "no crontab for". Every program starts through World.environment, whose guard keeps real
schedulers out of reach.
"""

import os
import plistlib
import pwd
import re
import shlex
import sys

from wl_acc_support import Launch, SCHEDULER_PROGRAMS, Step, copy_root, plugin_cli, snapshot, write_file

FAKE_SCHEDULER = r"""#!/bin/sh
# Synthetic scheduler program, named by its file (acceptance harness). It changes nothing outside <run>/sched.
state="${0%/*}/../sched"
name="${0##*/}"
PATH=/usr/bin:/bin
n=1
while [ -e "$state/call-$n" ]; do n=$((n + 1)); done
call="$state/call-$n"
{ printf '%s\n' "$name"; for a in "$@"; do printf '%s\n' "$a"; done; } > "$call"
printf '%s' "${LC_ALL-}" > "$call.lc_all"
while IFS= read -r path; do
  if [ -e "$path" ] || [ -h "$path" ]; then printf '%s\n' "$path"; fi
done < "$state/watch" > "$call.sees"
if [ "$name $*" = "crontab -" ]; then cat > "$call.stdin"; fi
for a in "$@"; do
  if [ -f "$state/$name.fail.$a" ]; then cat "$state/$name.fail.$a" >&2; exit 1; fi
done
refuse() { echo "$1" >&2; exit "$2"; }
case "$name $*" in
  "crontab -l") [ -e "$state/table" ] || refuse "no crontab for tester" 1; cat "$state/table"
                if [ -e "$state/edit" ]; then cat "$state/edit" >> "$state/table"; rm "$state/edit"; fi
                if [ -e "$state/break" ]; then mv "$state/break" "$state/crontab.fail.-l"; fi ;;
  "crontab -") cat "$call.stdin" > "$state/table" ;;
  "launchctl bootout "*) [ -e "$state/loaded" ] || refuse "Boot-out failed: 3: No such process" 3
                         rm "$state/loaded" ;;
  "launchctl bootstrap "*) [ ! -e "$state/loaded" ] || refuse "Bootstrap failed: 5: Input/output error" 5
                           : > "$state/loaded" ;;
  "launchctl print "*) [ -e "$state/loaded" ] || refuse "Could not find service" 113 ;;
  "systemctl --user is-active "*) [ -e "$state/enabled" ] || refuse "inactive" 3 ;;
  "systemctl --user enable "*) : > "$state/enabled" ;;
  "systemctl --user disable "*) [ -e "$state/enabled" ] || refuse "Failed to disable unit: it does not exist" 1
                                rm "$state/enabled" ;;
esac
exit 0
"""

LABEL = "local.worklog-weekly"
DOMAIN = f"gui/{os.getuid()}"
TIMER = "worklog-weekly.timer"
BEGIN, END = b"# BEGIN worklog-weekly", b"# END worklog-weekly"
SLOTS = [(1, 9, 0), (2, 9, 0), (5, 17, 5)]  # weekday (Monday is 1), hour, minute
CRON_TIMES = ["0 9 * * 1", "0 9 * * 2", "5 17 * * 5", "@reboot"]
SYSTEM_PATH = ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]
SCHEDULERS = ("launchd", "systemd", "cron")
PROBES = (["systemctl", "--user", "show-environment"], ["crontab", "-l"])
LOAD_CALLS = {  # the changing calls of a successful install; {plist} is filled in by Machine.load_calls
    "launchd": [["launchctl", "bootout", f"{DOMAIN}/{LABEL}"], ["launchctl", "bootstrap", DOMAIN, "{plist}"]],
    "systemd": [["systemctl", "--user", "daemon-reload"], ["systemctl", "--user", "enable", "--now", TIMER]],
    "cron": [["crontab", "-"]],
}
UNLOAD_CALLS = {
    "launchd": [["launchctl", "bootout", f"{DOMAIN}/{LABEL}"]],
    "systemd": [["systemctl", "--user", "disable", "--now", TIMER], ["systemctl", "--user", "daemon-reload"]],
    "cron": [["crontab", "-"]],
}
QUESTIONS = {  # asked only after the first call of UNLOAD_CALLS failed, so they are no PROBES
    "launchd": ["launchctl", "print", f"{DOMAIN}/{LABEL}"],
    "systemd": ["systemctl", "--user", "is-active", TIMER],
}

# Ends of link targets that are not worklog's own, however much they look like `scripts/worklog`.
FOREIGN_TARGETS = ("sbin/worklog", "myscripts/worklog", "scripts/worklog-old", "tools/worklog")


def read_bytes(path):
    with open(path, "rb") as stream:
        return stream.read()


class Call:
    """One call of a fake: its argument vector, and which watched paths existed at that moment."""

    def __init__(self, base):
        self.argv = read_bytes(base).decode().splitlines()
        self.sees = read_bytes(base + ".sees").decode().splitlines()
        self.lc_all = read_bytes(base + ".lc_all").decode()


class Run:
    """One command: exit status, output, the scheduler calls it made, and the world before and after it."""

    def __init__(self, result, calls, before, after):
        self.status, self.stdout, self.stderr = result.status, result.stdout, result.stderr
        self.calls, self.before, self.after = calls, before, after

    def changing(self):
        """Every call that is not one of the always allowed PROBES."""
        return [call for call in self.calls if call.argv not in PROBES]

    def changing_argv(self):
        return [call.argv for call in self.changing()]


class Machine:

    def __init__(self, world, programs=SCHEDULER_PROGRAMS, entry=None):
        self.w = world
        self.entry = entry or plugin_cli()
        self.state = os.path.join(world.run, "sched")
        os.makedirs(self.state)
        os.makedirs(world.home, exist_ok=True)
        for program in programs:
            write_file(os.path.join(world.bin, program), FAKE_SCHEDULER, 0o755)

        self.link = os.path.join(world.home, ".local", "bin", "worklog")
        self.plist = os.path.join(world.home, "Library", "LaunchAgents", LABEL + ".plist")
        self.config_json = os.path.join(world.worklog, "config.json")
        self.logs = os.path.join(world.worklog, "logs")
        self.table = os.path.join(self.state, "table")
        self.use_unit_directory(os.path.join(world.config, "systemd", "user"))

    def use_unit_directory(self, directory):
        self.units = [os.path.join(directory, "worklog-weekly" + suffix) for suffix in (".service", ".timer")]
        self.definitions = {"launchd": [self.plist], "systemd": self.units, "cron": []}
        watched = [self.link, self.plist, *self.units, self.config_json, self.logs]
        write_file(os.path.join(self.state, "watch"), "".join(path + "\n" for path in watched))

    # ---- preparing ----------------------------------------------------------------------------------------------

    def fail(self, program, argument, message="synthetic failure"):
        """Make every call of `program` with this argument fail; returns the file whose removal ends that."""
        return write_file(os.path.join(self.state, f"{program}.fail.{argument}"), message + "\n")

    def set_table(self, content):
        write_file(self.table, content)

    def after_next_read(self, added=None, failure=None):
        """Once the crontab has been read, add these bytes to it, or make every later read fail."""
        if added:
            write_file(os.path.join(self.state, "edit"), added)
        if failure:
            write_file(os.path.join(self.state, "break"), failure + "\n")

    def set_link(self, target):
        os.makedirs(os.path.dirname(self.link), exist_ok=True)
        if os.path.lexists(self.link):
            os.remove(self.link)
        os.symlink(target, self.link)

    # ---- running ------------------------------------------------------------------------------------------------

    def tree(self):
        """The world without the fakes' log of calls (their state, such as the crontab, is part of it)."""
        return {path: entry for path, entry in snapshot(self.w.run).items() if not path.startswith("sched/call-")}

    def call_files(self):
        numbers = sorted(int(name[5:]) for name in os.listdir(self.state) if re.match(r"^call-\d+$", name))
        return [os.path.join(self.state, f"call-{number}") for number in numbers]

    def run(self, *args, entry=None, **step):
        """Run the plugin CLI in the world as it is now (nothing is restored between runs)."""
        login = pwd.getpwuid(os.getuid()).pw_name
        step["env"] = {"USER": login, "LOGNAME": login, **step.get("env", {})}
        launch = Launch("plugin", [sys.executable, entry or self.entry], [self.w.python_shim()])
        before, seen = self.tree(), len(self.call_files())
        result = self.w.run_step(launch, Step(*args, **step))
        calls = [Call(path) for path in self.call_files()[seen:]]
        return Run(result, calls, before, self.tree())

    def install(self, scheduler, *args, **step):
        return self.run("install", "--scheduler", scheduler, *args, **step)

    # ---- expected values ----------------------------------------------------------------------------------------

    def load_calls(self, scheduler):
        return [[self.plist if word == "{plist}" else word for word in call] for call in LOAD_CALLS[scheduler]]

    def job_environment(self, model=None):
        directories = [self.w.python_shim(), os.path.dirname(model or self.w.model_bin), *SYSTEM_PATH]
        return {"PATH": ":".join(dict.fromkeys(directories)), "WORKLOG_HOME": self.w.worklog}

    def job_command(self):
        return [self.link, "weekly"]

    # ---- reading ------------------------------------------------------------------------------------------------

    def read_plist(self):
        return plistlib.loads(read_bytes(self.plist))

    def read_units(self):
        return [unit_settings(read_bytes(path).decode("utf-8")) for path in self.units]

    def cron_block(self):
        """(bytes outside the block, [CronLine]) of the current table, which must hold exactly one block."""
        outside, block = split_table(read_bytes(self.table))
        lines = [line for line in block.decode("utf-8").split("\n") if line and not line.startswith("#")]
        return outside, [CronLine(line) for line in lines]


def split_table(table):
    """(everything outside the marked block, the lines between its marks)."""
    blocks = re.findall(rb"(?ms)^" + BEGIN + rb"\n(.*?)^" + END + rb"(?:\n|\Z)", table)
    if len(blocks) != 1 or table.count(BEGIN) != 1 or table.count(END) != 1:
        raise AssertionError(f"the crontab does not hold exactly one marked block: {table!r}")
    whole = re.search(rb"(?ms)^" + BEGIN + rb"\n.*?^" + END + rb"(?:\n|\Z)", table)
    return table[:whole.start()] + table[whole.end():], blocks[0]


def as_cron_passes_it(command):
    """The two forms in which /bin/sh can get a crontab command, by the name of what cron does to `\\%`.

    Cron scans the command: a backslash makes the next character literal, and the first other `%` ends the command
    (the rest would be its standard input). Some crons remove the backslash of `\\%`, others leave it to the shell.
    """
    parts = re.findall(r"(?s)\\.|.", command)
    if "%" in parts:
        raise AssertionError(f"cron would cut the command at an unescaped %: {command!r}")
    return {"removes the backslash": "".join("%" if part == "\\%" else part for part in parts),
            "leaves the backslash": command}


class CronLine:
    """A crontab line as cron and then the shell read it. What it runs must not depend on the cron in use."""

    def __init__(self, line):
        match = re.match(r"^(@reboot|(?:\S+[ \t]+){4}\S+)[ \t]+(.*)$", line)
        if not match:
            raise AssertionError(f"not a crontab line: {line!r}")
        self.time = " ".join(match.group(1).split())
        self.shell_commands = as_cron_passes_it(match.group(2))

        words, other_words = [shlex.split(command) for command in self.shell_commands.values()]
        if words != other_words:
            raise AssertionError(f"the job depends on whether cron removes the backslash of \\%: {line!r}")
        if os.path.basename(words[0]) != "env":
            raise AssertionError(f"the command does not start with env: {line!r}")
        count = next((index for index, word in enumerate(words[1:]) if "=" not in word), len(words) - 1)
        assignments, rest = words[1:1 + count], words[1 + count:]
        self.environment = dict(word.split("=", 1) for word in assignments)
        redirect = next((index for index, word in enumerate(rest) if word.startswith(">>")), len(rest))
        self.command, self.redirect = rest[:redirect], "".join(rest[redirect:])


# ---------------------------------------------------------------------------------------------------------------
# systemd unit files, read by the rules of systemd.syntax(7), systemd.unit(5) and systemd.service(5)
# ---------------------------------------------------------------------------------------------------------------

UNIT_ESCAPES = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v", "\\": "\\", '"': '"',
                "'": "'", "s": " "}
UNIT_TOKEN = re.compile(r"\\x([0-9a-fA-F]{2})|\\([0-7]{3})|\\(.)|(.)")


def unit_settings(text):
    """[(section, key, value)] in file order."""
    found, section = [], None
    for line in text.split("\n"):
        line = line.strip()
        if not line or line[0] in "#;":
            continue
        if line.startswith("["):
            section = line.strip("[]")
            continue
        key, separator, value = line.partition("=")
        if not separator or value.endswith("\\"):
            raise AssertionError(f"not a one-line setting: {line!r}")
        found.append((section, key.strip(), value.strip()))
    return found


def values_of(settings, section, key):
    return [value for place, name, value in settings if (place, name) == (section, key)]


def unit_words(value):
    """Split a value into words and undo quotes, C escapes and `%%`."""
    words, word, quote = [], None, None
    for match in UNIT_TOKEN.finditer(value):
        code, octal, escape, char = match.groups()
        if code or octal:
            word = (word or "") + chr(int(code, 16) if code else int(octal, 8))
        elif escape:
            if escape not in UNIT_ESCAPES:
                raise AssertionError(f"systemd ignores a setting with the unknown escape \\{escape}: {value!r}")
            word = (word or "") + UNIT_ESCAPES[escape]
        elif char == quote:
            quote = None
        elif quote is None and char in "\"'":
            quote, word = char, word or ""
        elif quote is None and char in " \t":
            words, word = words + ([word] if word is not None else []), None
        else:
            word = (word or "") + char
    if quote:
        raise AssertionError(f"unbalanced quote: {value!r}")
    return [without_specifiers(word) for word in words + ([word] if word is not None else [])]


def without_specifiers(word):
    if re.search(r"%(?!%)", word.replace("%%", "")):
        raise AssertionError(f"systemd would expand a % specifier in {word!r}")
    return word.replace("%%", "%")


def unit_environment(settings):
    """The variables of all Environment= lines; `$` has no special meaning there."""
    return dict(word.split("=", 1) for value in values_of(settings, "Service", "Environment")
                for word in unit_words(value))


def unit_command(settings):
    """The argument vector of ExecStart=. `$` is literal in the program's path; an argument writes it as `$$`."""
    (value,) = values_of(settings, "Service", "ExecStart")
    program, *arguments = unit_words(value)
    for argument in arguments:
        if "$" in argument.replace("$$", ""):
            raise AssertionError(f"systemd would expand a variable in {argument!r}")
    return [program] + [argument.replace("$$", "$") for argument in arguments]


def calendar_slot(value):
    """(weekday, hour, minute) of an OnCalendar= value such as `Fri *-*-* 17:05:00`."""
    match = re.match(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*(?: \*-\*-\*)? (\d{1,2}):(\d\d)(?::00)?$", value)
    if not match:
        raise AssertionError(f"not a weekly time: {value!r}")
    weekday = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun").index(match.group(1)) + 1
    return weekday, int(match.group(2)), int(match.group(3))


# ---------------------------------------------------------------------------------------------------------------
# Copies of the plugin with a version
# ---------------------------------------------------------------------------------------------------------------

def versioned_plugin(world, name, version):
    """A copy of the plugin tree in <base>/<name> with this version, or without a manifest when None. Returns the
    entry point's real path."""
    entry, root = copy_root(plugin_cli(), os.path.join(world.base, name))
    manifest = os.path.join(root, ".claude-plugin", "plugin.json")
    if version is not None:
        write_file(manifest, '{"name": "worklog", "version": "%s"}\n' % version)
    elif os.path.exists(manifest):
        os.remove(manifest)
    return os.path.realpath(entry)


def cached_plugin(world, directory, version, parent="worklog"):
    """A copy of the plugin as Claude Code's plugin cache holds it, in <base>/cache/<parent>/<directory>, whose manifest
    names `version`. Returns the entry point's path."""
    target = os.path.join(world.base, "cache", parent, directory)
    entry, root = copy_root(plugin_cli(), os.path.join(world.base, "copying", parent, directory))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    os.rename(root, target)
    for manifest in (os.path.join(".claude-plugin", "plugin.json"), "plugin.json"):
        write_file(os.path.join(target, manifest), '{"name": "worklog", "version": "%s"}\n' % version)
    return os.path.join(target, os.path.relpath(entry, root))
