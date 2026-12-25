"""Report detection inside a plugin: `/<ns>:weekly-report` and a quoted path to the CLI.

The frozen CLI does not recognise these forms, so each case is written twice: the plugin reads the new form, the frozen
CLI reads its plain twin (`/weekly-report`, an unquoted path). Both must show the same sessions in the digests of the
two weeks, apart from the command's name. A session or a week that only made the report is not shown. Forms that are no
report request, and the plain command, are compared directly.
"""

import unittest

from test_diff_digest import comparable, plant_old_transcript, week_range
from wl_acc_support import AcceptanceCase, FRIDAYS, Step, plugin_launch, reference_launch
from wl_acc_transcripts import commit_output

PLAIN = "weekly-report"
NAMESPACED = "worklog:weekly-report"
W1, W2 = "2026-12-10", "2026-12-17"  # days inside the windows that close on F1 and F2
F1, F2 = "2026-12-11", FRIDAYS["last"]
MTIME = "2026-12-20T10:00:00"


def stamp(day, clock="10:00:00"):
    return f"{day}T{clock}"


def typed(command, day):
    return lambda t: t.user(f"/{command}", stamp(day))


def wrapper(command, day):
    return lambda t: t.command(command, "last", stamp(day))


def wrapper_without_slash(command, day):
    text = f"<command-name>{command}</command-name>\n<command-args></command-args>"
    return lambda t: t.user(text, stamp(day))


def goal_wrapper(command, day):
    return lambda t: t.command("goal", f"/{command} last", stamp(day))


def goal_typed(command, day):
    return lambda t: t.user(f"/goal /{command} last", stamp(day))


def shell(command, day):
    def add(t):
        t.user("what did I do last week", stamp(day))
        t.tool_use("Bash", {"command": command}, stamp(day, "10:00:30"))
    return add


def edit(day):
    return lambda t: t.edit("/work/alpha/a.py", stamp(day, "10:05:00"))


def commit(day):
    return lambda t: t.tool_result(commit_output("main", "abc1234", "Synthetic commit"), stamp(day, "10:05:00"))


def subagent(day):
    return lambda t: t.tool_use("Agent", {"prompt": "x"}, stamp(day, "10:05:00"))


def work(day):
    def add(t):
        t.user("now implement the exporter", stamp(day))
        edit(day)(t)
    return add


class Twin:
    """One session in the new form and in its plain form, and the kinds it must get."""

    def __init__(self, name, new, plain, kind, segments, command=NAMESPACED):
        self.name, self.new, self.plain, self.kind = name, new, plain, kind
        self.segments, self.command = segments, command


def opening_twin(name, form, command=NAMESPACED, tail=""):
    """The session opens with the request, edits a file and goes on with other work in the next window."""
    follow_up = [edit(W1), work(W2)]
    return Twin(name, [form(command + tail, W1)] + follow_up, [form(PLAIN + tail, W1)] + follow_up,
                "report", {F1: "report", F2: "work"}, command)


def later_twin(name, form, new, plain, extra=None, later_kind=None):
    """Work first; the later window holds the request, alone (a report) or with `extra` output (work by default)."""
    after = [extra(W2)] if extra else []
    later_kind = later_kind or ("work" if extra else "report")
    return Twin(name, [work(W1), form(new, W2)] + after, [work(W1), form(plain, W2)] + after,
                "work", {F1: "work", F2: later_kind})


COMMAND_TWINS = [
    opening_twin("typed", typed),
    opening_twin("typed-arguments", typed, tail=" last"),
    opening_twin("typed-newline", typed, tail="\nlast"),
    opening_twin("typed-punctuation", typed, tail="."),
    opening_twin("typed-every-namespace-character", typed, command="My.plug_in-2:weekly-report"),
    opening_twin("wrapper", wrapper),
    opening_twin("wrapper-without-slash", wrapper_without_slash),
    opening_twin("goal-wrapper", goal_wrapper),
    opening_twin("goal-typed", goal_typed),
    later_twin("later-typed", typed, NAMESPACED, PLAIN),
    later_twin("later-wrapper", wrapper, NAMESPACED, PLAIN),
    later_twin("later-typed-edit", typed, NAMESPACED, PLAIN, edit),
    later_twin("later-typed-commit", typed, NAMESPACED, PLAIN, commit),
    later_twin("later-typed-subagent", typed, NAMESPACED, PLAIN, subagent),
    # A subagent rules out a report, but neither it nor a wrapper command counts as a prompt or as output.
    later_twin("later-wrapper-subagent", wrapper, NAMESPACED, PLAIN, subagent, later_kind="empty"),
]


def shell_twin(name, new, plain, extra=None):
    after = [extra(W2)] if extra else []
    kind = "work" if extra else "report"
    return Twin(name, [shell(new, W2)] + after, [shell(plain, W2)] + after, kind, {F2: kind})


# Transcripts from versions up to 0.1.1 name `bin/worklog`, later ones `scripts/worklog`.
SAVE_NEW = '"/a b/bin/worklog" save --draft'
SAVE_SCRIPTS = '"/a b/skills/weekly-report/../../scripts/worklog" save --draft'
SAVE_PLAIN = "/a/bin/worklog save --draft"
SHELL_TWINS = [
    shell_twin("digest-unquoted", "/a/bin/worklog digest --json", "/a/bin/worklog digest --json"),
    shell_twin("digest-single-quoted", "'/a b/bin/worklog' digest --json", "/a/bin/worklog digest --json"),
    shell_twin("report-double-quoted", '"/a b/bin/worklog" report', "/a/bin/worklog report"),
    shell_twin("scripts-unquoted", "/a/scripts/worklog digest --json", "/a/bin/worklog digest --json"),
    shell_twin("scripts-single-quoted", "'/a b/scripts/worklog' report", "/a/bin/worklog report"),
    shell_twin("scripts-double-quoted", SAVE_SCRIPTS, SAVE_PLAIN),
    shell_twin("scripts-with-edit", SAVE_SCRIPTS, SAVE_PLAIN, edit),
    later_twin("later-scripts-save", shell, SAVE_SCRIPTS, SAVE_PLAIN),
    shell_twin("save-double-quoted", SAVE_NEW, SAVE_PLAIN),
    shell_twin("save-with-edit", SAVE_NEW, SAVE_PLAIN, edit),
    later_twin("later-save", shell, SAVE_NEW, SAVE_PLAIN),
]

# Text that is no report request. Typed, it is an ordinary prompt; as a command name, it is an ordinary command.
LOOKALIKE_COMMANDS = ["x:weekly-reporter", "x:weekly-report-extra", "x:weekly-report_extra", "x:weekly-report2",
                      "x:weekly-report:extra", "x:my-weekly-report", ":weekly-report", "x::weekly-report",
                      "a:b:weekly-report", "a b:weekly-report", "\u00e9:weekly-report"]
LOOKALIKE_SHELL = ['"/a b/bin/worklog" sweep', "'/a b/bin/worklog' window", '"/a b/bin/worklog" digestion',
                   '"/a b/scripts/worklog" sweep', '"/a b/scripts/worklog"save', '"/a b/scripts/worklog-old" save',
                   'worklog"" save', '"/a b/bin/worklog"save']


def direct_cases():
    """(name, events, kind) of the sessions that the plugin must still judge exactly as the frozen CLI does."""
    cases = []
    for number, command in enumerate(LOOKALIKE_COMMANDS):
        cases.append((f"typed-{number}", [typed(command, W2)], "work"))
        cases.append((f"goal-{number}", [goal_wrapper(command, W2)], "work"))
        cases.append((f"wrapper-{number}", [wrapper(command, W2), edit(W2)], "work"))
    cases += [(f"shell-{number}", [shell(command, W2)], "work") for number, command in enumerate(LOOKALIKE_SHELL)]
    cases.append(("later-in-prompt", [lambda t: t.user(f"please run /{NAMESPACED}", stamp(W2))], "work"))
    # Where the name of the plain command ends does not matter, unlike with a namespace.
    cases.append(("plain-longer-name", [typed("weekly-reporter", W2)], "report"))
    return cases


class ReportCommands(AcceptanceCase):

    def world_of(self, sessions):
        """A world with these (name, events)."""
        w = self.world(skill=False, model=False)
        plant_old_transcript(w)
        for name, events in sessions:
            t = w.transcript(cwd=w.make_repo("alpha"), branch="main", session=name)
            for event in events:
                event(t)
            w.add_transcript("-work-alpha", name, t, MTIME)
        return w

    def by_id(self, w, outcome, index):
        """The sessions of a digest by id, with the world's own directory taken out of the paths."""
        self.assert_ok(outcome, index)
        found = {}
        for session in outcome.json_out(index)["sessions"]:
            session["cwd"] = session["cwd"].replace(w.base, "<world>")
            found[session["session_id"]] = comparable(session)
        return found

    def frozen_weeks(self, w):
        outcome = w.execute(reference_launch(), [Step("sweep", "--all")] + [
            Step("digest", "--week", friday, "--json") for friday in (F1, F2)])
        return {friday: self.by_id(w, outcome, index) for index, friday in ((1, F1), (2, F2))}

    def plugin_weeks(self, w):
        outcome = w.execute(plugin_launch(), [Step("digest", *week_range(friday), "--json") for friday in (F1, F2)])
        return {friday: self.by_id(w, outcome, index) for index, friday in enumerate((F1, F2))}

    def check_twins(self, twins):
        reference = self.frozen_weeks(self.world_of([(twin.name, twin.plain) for twin in twins]))
        for twin in twins:
            with self.subTest(anchor=twin.name):
                shown = [friday for friday in (F1, F2) if twin.name in reference[friday]]
                self.assertEqual(shown, [friday for friday, kind in sorted(twin.segments.items())
                                         if (twin.kind, kind) == ("work", "work")])
        plugin = self.plugin_weeks(self.world_of([(twin.name, twin.new) for twin in twins]))
        for twin in twins:
            for friday in (F1, F2):
                with self.subTest(case=twin.name, week=friday):
                    self.assertEqual(plugin[friday].get(twin.name),
                                     renamed(reference[friday].get(twin.name), twin.command))

    def test_a_namespaced_command_counts_as_the_plain_command_does(self):
        self.check_twins(COMMAND_TWINS)

    def test_a_quoted_path_to_the_cli_counts_as_an_unquoted_path_does(self):
        self.check_twins(SHELL_TWINS)

    def test_lookalikes_and_the_plain_command_count_as_before(self):
        cases = direct_cases()
        w = self.world_of([(name, events) for name, events, _kind in cases])
        reference = self.frozen_weeks(w)
        for name, _events, kind in cases:
            with self.subTest(anchor=name):
                self.assertEqual(name in reference[F2], kind == "work")
        self.assertEqual(self.plugin_weeks(w), reference)


def renamed(session, command):
    """The session with the plain command's name replaced in its prompts and goal."""
    if session is None:
        return None
    goal = session["goal"]
    return dict(session, prompts=[prompt.replace(PLAIN, command) for prompt in session["prompts"]],
                goal=goal.replace(PLAIN, command) if goal else goal)


if __name__ == "__main__":
    unittest.main()
