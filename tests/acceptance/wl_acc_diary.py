"""A diary of simulated work: sessions whose transcripts grow while the clock moves, and the program run in between.

Every work entry is a commit with a token of its own (`T0001`, `T0002`, ...), because a digest lists every commit but
only the first prompts. So the tokens of a digest tell exactly which entries it holds, and how often.

`Diary.run` first writes the transcripts as they are at the given time (entries stamped later are not there yet, and
the change time is the one of the last entry), then runs the program without restoring the world and returns a `Run`.
A run that changes a transcript, or writes into the store of the original tool, is noted in `Diary.trespasses`.
`DiaryCase.diary` makes a diary whose trespasses fail the test when it ends, apart from the test's own assertions.
"""

import collections
import datetime
import os
import re
import stat

from wl_acc_support import (AcceptanceCase, DEFAULT_TZ, Step, make_private_dirs, plugin_launch, read_file, snapshot,
                            tree_differences, write_file)
from wl_acc_transcripts import commit_output

TOKEN = re.compile(r"\bT\d{4}\b")
SKIP_WRAPPER = "<command-message>worklog:skip</command-message>\n<command-name>/worklog:skip</command-name>"
DIGEST_HEADING = "\n# Digest\n\n"  # what precedes the digest in the text for the model


def moment(text):
    return datetime.datetime.fromisoformat(text)


def day_after(date, days=1):
    return (datetime.date.fromisoformat(date) + datetime.timedelta(days=days)).isoformat()


def tokens_in(text):
    """How often each token occurs in the text."""
    return collections.Counter(TOKEN.findall(text or ""))


def once(tokens):
    return collections.Counter(list(tokens))


class DiarySession:
    """One session. Entries are added with their local time; `at=None` writes an entry without a timestamp."""

    def __init__(self, diary, name, repo, project):
        self.diary, self.name, self.project = diary, name, project
        self.cwd = diary.w.make_repo(repo)
        self.entries = []  # (time from which the entry is in the file, method of Transcript, arguments)

    def add(self, method, text, at, **extra):
        since = moment(at) if at else self.entries[-1][0]
        self.entries.append((since, method, text, at, extra))
        return self

    def prompt(self, text, at, **extra):
        return self.add("user", text, at, **extra)

    def skip(self, at):
        """`/worklog:skip` as Claude Code 2.1.358 writes it: the wrapper without arguments, the text of the command as
        a flagged entry, and the answer."""
        self.prompt(SKIP_WRAPPER, at, parentUuid=None, isSidechain=False, promptId="p-skip", turnOrigin="human")
        self.add("user_text_block", "Reply with exactly the text below and nothing else.", at, isMeta=True,
                 turnCompanion=True, promptId="p-skip")
        return self.add("assistant", "Worklog will leave this conversation out of every report from now on.", at)

    def compact(self, summary, at):
        """`/compact` as Claude Code 2.1.358 writes it. A fork made afterwards begins with these entries."""
        self.add("metadata", "system", at, subtype="compact_boundary", content="Conversation compacted", isMeta=False)
        self.prompt("This session is being continued from a previous conversation that ran out of context.\n\n"
                    "Summary:\n" + summary, at, isVisibleInTranscriptOnly=True, isCompactSummary=True)
        self.prompt("<local-command-caveat>The command below was run directly in Claude Code.</local-command-caveat>",
                    at, isMeta=True)
        self.prompt("<command-name>/compact</command-name>\n            <command-message>compact</command-message>\n"
                    "            <command-args></command-args>", at)
        self.prompt("<local-command-stdout>Compacted (ctrl+o to see full summary)</local-command-stdout>", at)
        blob = {"role": "user", "content": [{"type": "text", "text": summary}]}
        return self.add("metadata", "api-request-blob", at, message=blob)

    def work(self, *times):
        """One commit per time. Returns the tokens; the token is the subject of the commit."""
        tokens = []
        for at in times:
            token = self.diary.new_token()
            self.add("tool_result", commit_output("main", "abc1234", token), at)
            self.diary.work[token] = self.entries[-1][0]
            tokens.append(token)
        return tokens

    def started(self, now):
        return any(entry[0] <= now for entry in self.entries)

    def write(self, now):
        """Write the transcript as it is at `now`."""
        present = [entry for entry in self.entries if entry[0] <= now]
        t = self.diary.w.transcript(cwd=self.cwd, branch="main", session=self.name)
        for _since, method, text, at, extra in present:
            getattr(t, method)(text, at, **extra)
        last = max(entry[0] for entry in present).isoformat()
        self.diary.w.add_transcript(self.project, self.name, t, last)


class Run:
    """One run of the program: its result, what it gave to the model, and which reports it wrote or changed."""

    def __init__(self, result, prompts, before, after, log):
        self.status, self.stdout, self.stderr = result.status, result.stdout, result.stderr
        self.prompts, self.before, self.after, self.log = prompts, before, after, log

    @property
    def digest(self):
        """The digest of the only model call, as the program made it."""
        if len(self.prompts) != 1:
            raise AssertionError(f"{len(self.prompts)} model calls instead of one; stderr: {self.stderr[-600:]}")
        return self.prompts[0].split(DIGEST_HEADING, 1)[1]

    @property
    def tokens(self):
        return tokens_in(self.digest)

    def written(self):
        """The names of the files below reports/ that are new or have another content."""
        return sorted(name for name, text in self.after.items() if self.before.get(name) != text)


class Diary:

    def __init__(self, world, launch=None):
        self.w, self.launch = world, launch or plugin_launch()
        self.sessions, self.work, self.deleted, self.trespasses = [], {}, set(), []
        self.reports = os.path.join(world.worklog, "reports")
        self.log_file = os.path.join(world.worklog, "logs", "worklog.log")

    # ---- the work -----------------------------------------------------------------------------------------------

    def new_token(self):
        return f"T{len(self.work) + 1:04d}"

    def session(self, name, repo="alpha", project="-work-alpha"):
        session = DiarySession(self, name, repo, project)
        self.sessions.append(session)
        return session

    def between(self, start, end):
        """The tokens of the entries stamped in (start, end]."""
        return once(token for token, at in self.work.items() if moment(start) < at <= moment(end))

    def write_transcripts(self, now):
        for session in self.sessions:
            if session.name not in self.deleted and session.started(moment(now)):
                session.write(moment(now))

    def delete_older_than(self, days, now):
        """What Claude Code does with transcripts that did not change for so long."""
        limit = moment(now) - datetime.timedelta(days=days)
        for session in self.sessions:
            changes = [entry[0] for entry in session.entries if entry[0] <= moment(now)]
            path = os.path.join(self.w.projects, session.project, session.name + ".jsonl")
            if changes and max(changes) < limit and os.path.exists(path):
                os.remove(path)
                self.deleted.add(session.name)

    # ---- reports and other files ----------------------------------------------------------------------------------

    def add_report(self, name, text="- Written earlier.\n"):
        path = os.path.join(self.reports, name)
        make_private_dirs(os.path.dirname(path), self.w.run)
        return write_file(path, text)

    def printed_path(self, name):
        """What a command that wrote this report prints: its full path on a line."""
        return os.path.join(self.reports, name) + "\n"

    def report(self, name):
        path = os.path.join(self.reports, name)
        return read_file(path) if os.path.isfile(path) else None

    def report_texts(self):
        names = os.listdir(self.reports) if os.path.isdir(self.reports) else []
        paths = {name: os.path.join(self.reports, name) for name in sorted(names)}
        return {name: read_file(path) for name, path in paths.items() if os.path.exists(path)}  # no dangling symlink

    def log_text(self):
        return read_file(self.log_file) if os.path.isfile(self.log_file) else ""

    def model(self, works=True, answer=None):
        """Whether the model answers with a report (of the given text) from now on, or fails."""
        for name in os.listdir(self.w.capture):
            if name.startswith("reply."):
                os.remove(os.path.join(self.w.capture, name))
        self.w.set_reply(stdout=answer, status=None if works else 1, stderr=None if works else "model is down\n")

    # ---- running --------------------------------------------------------------------------------------------------

    def transcript_state(self):
        """Every transcript with its mode, size, change time and content."""
        found = {}
        for current, _directories, names in os.walk(self.w.projects):
            for name in names:
                path = os.path.join(current, name)
                status = os.stat(path)
                found[path] = (stat.S_IMODE(status.st_mode), status.st_mtime_ns, status.st_ino, read_file(path))
        return found

    def store_state(self):
        """sessions/ and state.json of the original tool."""
        state = snapshot(self.w.worklog) if os.path.isdir(self.w.worklog) else {}
        return {path: entry for path, entry in state.items() if path.split(os.sep)[0] in ("sessions", "state.json")}

    def model_calls(self):
        numbers = [int(match.group(1)) for match in (re.match(r"^call-(\d+)\.stdin$", name)
                                                     for name in os.listdir(self.w.capture)) if match]
        return sorted(numbers)

    def run(self, *args, now, **step):
        self.write_transcripts(now)
        transcripts, store = self.transcript_state(), self.store_state()
        reports, calls, log = self.report_texts(), self.model_calls(), self.log_text()

        result = self.w.run_step(self.launch, Step(*args, now=now, **step))

        if self.transcript_state() != transcripts:
            self.trespasses.append(f"{args} at {now} changed a transcript")
        for problem in tree_differences(store, self.store_state()):
            self.trespasses.append(f"{args} at {now} changed the store of the original tool: {problem[:300]}")
        new = [number for number in self.model_calls() if number not in calls]
        prompts = [read_file(os.path.join(self.w.capture, f"call-{number}.stdin")) for number in new]
        return Run(result, prompts, reports, self.report_texts(), self.log_text()[len(log):])

    def everything_written(self):
        """All text the program left behind: the data directory and what it gave to the model and the notifiers."""
        places = (self.w.worklog, self.w.capture)
        return "\n".join(entry.content for place in places if os.path.isdir(place)
                         for entry in snapshot(place).values())


class DiaryCase(AcceptanceCase):

    def diary(self, *reports, world=None, tz=DEFAULT_TZ):
        """A diary in a new world (or the given one) that holds the named reports of earlier runs."""
        diary = Diary(world or self.world(tz=tz))
        for name in reports:
            diary.add_report(name)
        self.addCleanup(self.assertEqual, diary.trespasses, [], "what a run must leave alone")
        return diary
