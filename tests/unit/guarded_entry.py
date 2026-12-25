"""Run an entry point inside a fence: `python guarded_entry.py <root> <platform> <entry> [arguments...]`.

The scheduling tests start `scripts/worklog` through this file. An audit hook stops the process at once (exit status 99,
one line in `<root>/guard-violation`) when it is about to start a program or change a file outside `<root>`. Python's
own fallback matters here: a child whose environment has no PATH is looked up in /bin and /usr/bin, where this machine
has a real `systemctl`. The hook resolves each program name the way `subprocess` does, that fallback included.

`<platform>` is what the process sees as its operating system: `darwin` or `linux`. Reading is not restricted.
"""

import os
import platform
import runpy
import shutil  # noqa: F401 - loaded before the platform is replaced, as the next two are
import subprocess  # noqa: F401
import sys
import tempfile  # noqa: F401

VIOLATION_STATUS = 99
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
START_EVENTS = ("os.exec", "os.posix_spawn")
CHANGE_EVENTS = {  # event: the positions of the paths it changes
    "os.mkdir": (0,), "os.remove": (0,), "os.rmdir": (0,), "os.chmod": (0,), "os.truncate": (0,), "os.symlink": (1,),
    "os.rename": (0, 1), "os.link": (1,),
}


def is_inside(root, path):
    """True when the entry named by path lies in root; its directory is resolved, a final symlink is not."""
    full = os.path.join(os.getcwd(), os.fsdecode(path))
    parent = os.path.realpath(os.path.dirname(full))
    return os.path.join(parent, os.path.basename(full)).startswith(root + os.sep)


def found_program(name, environment):
    """The file a child would run for `name`, or None when there is none."""
    if os.sep in name:
        return name
    for directory in os.get_exec_path(environment):
        candidate = os.path.join(directory, name)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def is_allowed_program(root, name, environment):
    found = found_program(os.fsdecode(name), environment)
    return found is None or found == sys.executable or is_inside(root, found)


def opens_for_writing(path, mode, flags):
    if isinstance(path, int) or os.fsdecode(path) == os.devnull:
        return False
    return bool((flags or 0) & WRITE_FLAGS) or (isinstance(mode, str) and any(letter in mode for letter in "wax+"))


def is_violation(root, event, arguments):
    if event == "os.system":
        return True
    if event == "subprocess.Popen":
        executable, argv, _directory, environment = arguments
        first = argv if isinstance(argv, (str, bytes, os.PathLike)) else argv[0]
        return not is_allowed_program(root, executable or first, environment)
    if event in START_EVENTS:
        return not is_allowed_program(root, arguments[0], arguments[2])
    if event == "open":
        return opens_for_writing(*arguments) and not is_inside(root, os.path.realpath(os.fsdecode(arguments[0])))
    changed = [arguments[position] for position in CHANGE_EVENTS.get(event, ())]
    return any(not isinstance(path, int) and not is_inside(root, path) for path in changed)


def install_fence(root):
    stopping = []

    def stop_outside(event, arguments):
        if stopping or not is_violation(root, event, arguments):
            return
        stopping.append(event)
        with open(os.path.join(root, "guard-violation"), "a", encoding="utf-8") as handle:
            handle.write("%s %r\n" % (event, arguments[:2]))
        os._exit(VIOLATION_STATUS)

    sys.addaudithook(stop_outside)


def pretend_platform(name):
    system = {"darwin": "Darwin", "linux": "Linux"}[name]
    real = os.uname()
    sys.platform = name
    platform.system = lambda: system
    os.uname = lambda: os.uname_result((system,) + tuple(real)[1:])


def main():
    root, platform_name, entry = os.path.realpath(sys.argv[1]), sys.argv[2], sys.argv[3]
    pretend_platform(platform_name)
    install_fence(root)
    sys.argv = sys.argv[3:]
    runpy.run_path(entry, run_name="__main__")


if __name__ == "__main__":
    main()
