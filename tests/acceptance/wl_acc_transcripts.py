"""Synthetic transcript generator for the acceptance suite.

Everything produced here is invented: no real session, name, path or ticket key. A transcript is a JSONL file with
one JSON object per line, in the shape the Claude Code harness writes (entries with `type`, `timestamp`, `cwd`,
`gitBranch`, `isSidechain` and `message{role, content}`). The generator is also able to write damaged lines.

Timestamps are given as local wall-clock text (`"2026-12-18T17:00:01"`) and are written in one of three styles:
  "z"      UTC with a trailing Z and milliseconds, as the real transcripts do (default);
  "offset" local time with its UTC offset;
  "naive"  exactly as given, read by the CLI as local time.
Conversion to UTC uses the process time zone machinery with the TZ of the scenario, so the same wall-clock text lands
on the same instant the CLI computes. `Raw("...")` gives an exact timestamp text (for malformed and overflow cases).
"""

import contextlib
import datetime
import json
import os
import time


class Raw(str):
    """An exact timestamp text that the generator must not convert."""


@contextlib.contextmanager
def time_zone(name):
    """Run the block with the process time zone set to `name` (a TZ database name)."""
    previous = os.environ.get("TZ")
    os.environ["TZ"] = name
    time.tzset()
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = previous
        time.tzset()


def local_epoch(at, tz):
    """POSIX time of a local wall-clock text in the time zone `tz` (for os.utime)."""
    naive = datetime.datetime.fromisoformat(at)
    with time_zone(tz):
        return naive.timestamp()


def local_stamp(at, tz, style="z"):
    """Render a local wall-clock text as a transcript timestamp."""
    if isinstance(at, Raw):
        return str(at)
    if style == "naive":
        return at
    naive = datetime.datetime.fromisoformat(at)
    with time_zone(tz):
        aware = naive.astimezone()
    if style == "offset":
        return aware.isoformat(timespec="milliseconds")
    utc = aware.astimezone(datetime.timezone.utc)
    return utc.strftime("%Y-%m-%dT%H:%M:%S.") + f"{utc.microsecond // 1000:03d}Z"


OMIT = object()  # pass as cwd= or branch= to leave the key out of one entry


class Transcript:
    """Builds one transcript. Methods return self so calls chain; `render()` gives the file bytes."""

    def __init__(self, tz="America/Chicago", style="z", cwd=None, branch=None, session="session"):
        self.tz = tz
        self.style = style
        self.cwd = cwd
        self.branch = branch
        self.session = session
        self.lines = []
        self.counter = 0

    # ---- plumbing ---------------------------------------------------------------------------------------------

    def _entry(self, kind, at, cwd, branch, extra):
        self.counter += 1
        entry = {"type": kind, "uuid": f"{self.session}-{self.counter:05d}", "sessionId": self.session}
        if at is not None:
            entry["timestamp"] = local_stamp(at, self.tz, self.style)
        cwd = self.cwd if cwd is None else cwd
        branch = self.branch if branch is None else branch
        if cwd is not OMIT and cwd is not None:
            entry["cwd"] = cwd
        if branch is not OMIT and branch is not None:
            entry["gitBranch"] = branch
        entry["isSidechain"] = False
        entry.update(extra)
        return entry

    def add(self, entry):
        self.lines.append(json.dumps(entry).encode("utf-8"))
        return self

    def raw(self, data):
        """A line written exactly as given (bytes or str), for damaged-transcript cases."""
        self.lines.append(data if isinstance(data, bytes) else data.encode("utf-8"))
        return self

    def render(self):
        return b"\n".join(self.lines) + b"\n"

    # ---- user entries -----------------------------------------------------------------------------------------

    def user(self, text, at=None, cwd=None, branch=None, **extra):
        message = {"role": "user", "content": text}
        return self.add(self._entry("user", at, cwd, branch, dict(extra, message=message)))

    def user_blocks(self, blocks, at=None, cwd=None, branch=None, **extra):
        message = {"role": "user", "content": blocks}
        return self.add(self._entry("user", at, cwd, branch, dict(extra, message=message)))

    def user_text_block(self, text, at=None, **extra):
        return self.user_blocks([{"type": "text", "text": text}], at=at, **extra)

    def command(self, name, args="", at=None, **extra):
        """A slash command in the wrapper form the harness stores."""
        text = (f"<command-message>{name}</command-message>\n<command-name>/{name}</command-name>\n"
                f"<command-args>{args}</command-args>")
        return self.user(text, at=at, **extra)

    def tool_result(self, text, at=None, as_blocks=False, **extra):
        content = [{"type": "text", "text": text}] if as_blocks else text
        block = {"type": "tool_result", "tool_use_id": "toolu_synthetic", "content": content}
        return self.user_blocks([block], at=at, **extra)

    # ---- assistant entries ------------------------------------------------------------------------------------

    def assistant(self, text, at=None, cwd=None, branch=None, **extra):
        message = {"role": "assistant", "content": [{"type": "text", "text": text}]}
        return self.add(self._entry("assistant", at, cwd, branch, dict(extra, message=message)))

    def assistant_plain(self, text, at=None, **extra):
        message = {"role": "assistant", "content": text}
        return self.add(self._entry("assistant", at, None, None, dict(extra, message=message)))

    def tool_use(self, name, tool_input, at=None, **extra):
        block = {"type": "tool_use", "id": "toolu_synthetic", "name": name, "input": tool_input}
        message = {"role": "assistant", "content": [block]}
        return self.add(self._entry("assistant", at, None, None, dict(extra, message=message)))

    def edit(self, path, at=None, tool="Edit", **extra):
        key = "notebook_path" if tool == "NotebookEdit" else "file_path"
        return self.tool_use(tool, {key: path}, at=at, **extra)

    def metadata(self, kind, at=None, **extra):
        """An entry without a message (last-prompt, mode, permission-mode and similar)."""
        entry = self._entry(kind, at, OMIT, OMIT, extra)
        return self.add(entry)


def commit_output(branch, short, subject, root=False):
    marker = " (root-commit)" if root else ""
    return f"[{branch}{marker} {short}] {subject}\n 1 file changed, 2 insertions(+)"
