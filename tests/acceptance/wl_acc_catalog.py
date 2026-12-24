"""Session shapes for the digest comparison: one transcript per edge case that the frozen CLI's rules distinguish.

Each case names the weeks that must show the session, with the facts it must show there, and those that must not.
The facts are checked against the frozen CLI, so that a comparison of two empty digests cannot pass. The other entries
of a case (`kind`) say why a session or its part of a week is left out: only `work` is shown.
"""

import os

from wl_acc_support import FRIDAYS, Raw
from wl_acc_transcripts import OMIT, commit_output

D1 = "2026-12-17"  # a Thursday inside the window that closes on F2
W1, W2, W3 = "2026-12-10", D1, "2026-12-24"  # days inside the windows that close on F1, F2 and F3
F1, F2, F3 = "2026-12-11", FRIDAYS["last"], FRIDAYS["next"]
MTIME = "2026-12-27T10:00:00"  # after every entry
MTIME_UNSTAMPED = "2026-12-20T10:00:00"  # the only date of a transcript without timestamps
MR = "https://git.example.test/group/proj/-/merge_requests/77"
MR1 = "https://git.example.test/group/proj/-/merge_requests/45"
MR2 = "https://hub.example.test/org/repo/pull/34"
REPORT_LOOKALIKE_SKILLS = ("my-weekly-report", "weekly-report-extra", "x:weekly-reporter", "weekly-reports")


def at(clock, day=D1):
    return f"{day}T{clock}"


def stamp(day, clock="10:00:00"):
    return f"{day}T{clock}"


class SessionCase:
    """`weeks` maps a Friday to the facts its digest must show, or to None when the session must not appear there."""

    def __init__(self, name, build, weeks, project="-work-alpha", mtime=MTIME):
        self.name, self.build, self.weeks, self.project, self.mtime = name, build, weeks, project, mtime


def facts_or_none(expected, whole_kind="work", scratch=False):
    """The facts without `kind`, or None when the kind (of the session or of its part) or the project hides it."""
    kind = expected.get("kind", "work")
    if scratch or (kind, whole_kind) != ("work", "work"):
        return None
    return {key: value for key, value in expected.items() if key != "kind"}


def Case(name, build, expect, project="-work-alpha", week=F2):  # noqa: N802 - reads as a class in the tables
    mtime = MTIME if week == F2 else MTIME_UNSTAMPED
    weeks = {week: facts_or_none(expect, scratch=project != "-work-alpha")}
    return SessionCase(name, build, weeks, project, mtime)


def SegmentCase(name, build, fridays, parts=None, kind="work"):  # noqa: N802
    weeks = {friday: facts_or_none(expected, kind) for friday, expected in (parts or {}).items()}
    if kind != "work":
        weeks = dict.fromkeys(fridays)
    weeks.update({friday: None for friday in (F1, F2, F3) if friday not in fridays})
    return SessionCase(name, build, weeks)


def work_basic(t, w):
    t.user("Fix the login redirect for PROJ-123", at("10:00:00"))
    t.assistant("Looking at the redirect handler.", at("10:00:05"))
    t.edit("/work/alpha/auth.py", at("10:01:00"))
    t.edit("/work/alpha/views.py", at("10:01:30"), tool="Write")
    t.edit("/work/alpha/auth.py", at("10:02:00"), tool="MultiEdit")
    t.edit("/work/alpha/book.ipynb", at("10:02:30"), tool="NotebookEdit")
    t.tool_use("Edit", {"old_string": "a"}, at("10:02:40"))  # no path: counts nothing
    t.tool_result(commit_output("feature-x", "abc1234", "Fix login redirect"), at("10:03:00"))
    t.assistant(f"Opened {MR1} for review (PROJ-123, DEF-9).", at("10:05:00"))


def sidechain(t, w):
    t.user("Main question", at("10:00:00"))
    t.user("Sidechain question about SIDE-1", at("09:00:00"), isSidechain=True, cwd="/elsewhere", branch="side")
    t.assistant("Sidechain answer with SIDE-2", at("11:30:00"), isSidechain=True)
    t.edit("/work/alpha/side.py", at("11:31:00"), isSidechain=True)
    t.tool_result(f"[side abc9999] Sidechain commit {MR2}", at("11:32:00"), isSidechain=True)
    t.tool_use("Agent", {"prompt": "x"}, at("11:33:00"), isSidechain=True)
    t.assistant("Main answer", at("10:30:00"))


def compaction(t, w):
    # as Claude Code writes it: isMeta null, both other flags true
    t.user("This session is being continued. Summary mentions ZZZ-999.", at("10:00:00"), isMeta=None,
           isCompactSummary=True, isVisibleInTranscriptOnly=True)
    # each of the two flags is enough on its own: a program that honours only one of them must differ
    t.user("Compaction flag alone with WWW-666", at("10:00:05"), isCompactSummary=True)
    t.user("Transcript-only text with YYY-888", at("10:00:10"), isVisibleInTranscriptOnly=True)
    t.user("Meta text with XXX-777", at("10:00:20"), isMeta=True)
    t.user("Real question for AAA-1", at("10:01:00"), isMeta=False, isCompactSummary=None)
    t.user("Another real question", at("10:02:00"), isVisibleInTranscriptOnly=False)


def wrapper_noise(t, w):
    t.user("<system-reminder>Hook says hello NOISE-1</system-reminder>", at("10:00:00"))
    t.user("<local-command-stdout>ok</local-command-stdout>", at("10:00:01"))
    t.user("[Request interrupted by user]", at("10:00:02"))
    t.user("[Request interrupted by user for tool use]", at("10:00:03"))
    t.user("<bash-input>ls</bash-input>", at("10:00:04"))
    t.command("model", "opus", at("10:00:05"))
    t.command("clear", "", at("10:00:06"))
    t.user("   \n  ", at("10:00:07"))
    t.user("<div>this is a real prompt, not a wrapper</div>", at("10:01:00"))
    t.user("\n  padded real prompt  \n", at("10:02:00"))


def goal_wrapper(t, w):
    t.command("goal", "Ship the exporter", at("10:00:00"))
    t.user("Then look at the tests", at("10:01:00"))


def goal_raw(t, w):
    t.user("/goal Raw goal text", at("10:00:00"))


def goal_only_empty_args(t, w):
    t.command("goal", "", at("10:00:00"))
    t.user("/goal", at("10:00:30"))


def goal_multiple(t, w):
    t.command("goal", "First goal", at("10:00:00"))
    t.user("/goal Second goal", at("10:01:00"))
    t.command("goal", "", at("10:02:00"))


def goal_long(t, w):
    t.command("goal", "G" * 500, at("10:00:00"))


def goal_long_key_after_cut(t, w):
    t.user("/goal " + "x" * 450 + " PROJ-9", at("10:00:00"))


def goal_long_marker_after_cut(t, w):
    t.command("goal", "x" * 450 + " [worklog-report-job]", at("10:00:00"))


def many_prompts(t, w):
    for number in range(1, 8):
        extra = " LAST-77" if number == 7 else ""
        t.user(f"Prompt {number} " + ("p" * 340) + extra, at(f"10:0{number}:00"))


def jira_keys(t, w):
    t.user("Check UTF-8 and SHA-256 and RFC-2119 and ISO-8601, then ABC-12 and lowercase abc-3, A-1, TLS-13",
           at("10:00:00"))
    t.assistant("Related: DEF-7 and AES-256 and MD-5 and X9Y-42", at("10:01:00"))
    t.tool_result("Tool result mentions GHI-9 which must not be scanned", at("10:02:00"))


def mr_urls(t, w):
    t.user(f"Please look at {MR1} and https://git.example.test/a/b/-/merge_requests/1", at("10:00:00"))
    t.tool_result(f"remote: {MR2}\nremote: https://git.example.test/a/b/-/issues/5", at("10:01:00"))
    t.assistant(f"Created {MR1} and (https://git.example.test/c/d/-/merge_requests/9) and {MR2}", at("10:02:00"))


def commits(t, w):
    t.user("Commit the work", at("10:00:00"))
    t.tool_result(commit_output("main", "abcdef0", "First subject", root=True), at("10:01:00"))
    t.tool_result("[INFO] not a commit\n[main] no hash\n[a b abcdef0] spaced branch", at("10:01:30"))
    t.tool_result(commit_output("release/1.2", "0123456789abcdef", "  Second subject  ") + "\n"
                  + commit_output("main", "fedcba9", "Third subject"), at("10:02:00"), as_blocks=True)
    t.assistant("[main 1234567] a commit line in assistant text does not count", at("10:03:00"))


def report_typed(t, w):
    t.user("/weekly-report last", at("10:00:00"))
    t.assistant("- A bullet", at("10:01:00"))


def report_wrapper(t, w):
    t.command("weekly-report", "last", at("10:00:00"))
    t.assistant("- A bullet", at("10:01:00"))


def report_marker(t, w):
    t.user("[worklog-report-job]\nYou are running non-interactively.", at("10:00:00"))
    t.assistant("- A bullet", at("10:01:00"))


def marker_not_first(t, w):
    t.user("Hello", at("10:00:00"))
    t.user("[worklog-report-job] something", at("10:01:00"))


def skill_tool(skill, extra=None):
    def build(t, w):
        t.user("prepare my Wednesday update", at("10:00:00"))
        t.tool_use("Skill", {"skill": skill}, at("10:00:30"))
        t.assistant("- A bullet", at("10:01:00"))
        if extra:
            extra(t)
    return build


def bash_tool(command, extra=None):
    def build(t, w):
        t.user("what did I do last week", at("10:00:00"))
        t.tool_use("Bash", {"command": command}, at("10:00:30"))
        t.assistant("- A bullet", at("10:01:00"))
        if extra:
            extra(t)
    return build


def with_edit(t):
    t.edit("/work/alpha/x.py", at("10:02:00"))


def with_commit(t):
    t.tool_result(commit_output("main", "abc1234", "Commit during report"), at("10:02:00"))


def with_agent(t):
    t.tool_use("Agent", {"prompt": "x"}, at("10:02:00"))


def with_task(t):
    t.tool_use("Task", {"prompt": "x"}, at("10:02:00"))


def with_mr_url(t):
    t.tool_result(f"see {MR1}", at("10:02:00"))


def report_in_sidechain(t, w):
    t.user("prepare my Wednesday update", at("10:00:00"))
    t.tool_use("Skill", {"skill": "weekly-report"}, at("10:00:30"), isSidechain=True)


def empty_metadata_only(t, w):
    t.metadata("last-prompt", at("10:00:00"))
    t.metadata("permission-mode", at("10:05:00"), mode="default")


def empty_commands_only(t, w):
    t.command("model", "opus", at("10:00:00"))
    t.command("clear", "", at("10:00:05"))


def empty_assistant_only(t, w):
    t.assistant("I did something", at("10:00:00"))


def output_without_prompt_edit(t, w):
    t.edit("/work/alpha/a.py", at("10:00:00"))


def output_without_prompt_commit(t, w):
    t.tool_result(commit_output("main", "abc1234", "Skill driven commit"), at("10:00:00"))


def output_without_prompt_mr(t, w):
    t.assistant(f"Posted {MR1}", at("10:00:00"))


def ts_formats(t, w):
    t.user("Z with long fraction", Raw("2026-12-17T16:00:00.123456789Z"))
    t.user("lowercase z", Raw("2026-12-17T16:10:00z"))
    t.user("offset", Raw("2026-12-17T21:50:30+05:30"))
    t.user("naive", Raw("2026-12-17T11:00:00"))
    t.user("no fraction", Raw("2026-12-17T17:00:00Z"))


def ts_mixed_unusable(t, w):
    t.user("first with garbage", Raw("not-a-time"))
    t.user("second ok", at("10:00:00"))
    t.user("third non string", None, timestamp=12345)
    t.user("fourth empty", None, timestamp="")
    t.user("fifth null", None, timestamp=None)
    t.assistant("last ok", at("10:30:00"))


def ts_none_at_all(t, w):
    t.user("No timestamp anywhere", None)
    t.assistant("Answer", None)
    t.edit("/work/alpha/a.py", None)


def malformed_lines(t, w):
    t.user("First good prompt", at("10:00:00"))
    t.raw("{this is not json")
    t.raw("")
    t.raw("   ")
    t.raw(b'{"type": "user", "message": {"role": "user", "content": "bad utf8 \xff\xfe"}}')
    t.raw("[1, 2, 3]")
    t.raw('"just a string"')
    t.raw("null")
    t.user("Second good prompt", at("10:05:00"))
    t.raw('{"type": "user", "timestamp": "2026-12-17T')


def content_shapes(t, w):
    t.user("string content", at("10:00:00"))
    t.user_blocks([{"type": "text", "text": "block one"}, "stray", 5, {"type": "text", "text": "block two"},
                   {"type": "image", "source": {}}], at("10:01:00"))
    t.user_text_block("single block prompt", at("10:02:00"))
    t.add({"type": "user", "timestamp": "2026-12-17T16:03:00.000Z", "message": "message is a string"})
    t.add({"type": "user", "timestamp": "2026-12-17T16:04:00.000Z", "message": {"role": "user", "content": 7}})
    t.add({"type": "assistant", "timestamp": "2026-12-17T16:05:00.000Z", "message": {"role": "assistant",
                                                                                   "content": "plain assistant"}})
    t.add({"type": "assistant", "timestamp": "2026-12-17T16:06:00.000Z", "message": {"role": "assistant",
           "content": [{"type": "text", "text": "  "}, {"type": "text", "text": 5}, "x", {"type": "tool_use",
                                                                                     "name": "Write", "input": []}]}})
    t.tool_result("plain tool result with \n[main abc1234] Plain result commit", at("10:07:00"))
    t.tool_result(commit_output("main", "abc1235", "Block result commit"), at("10:08:00"), as_blocks=True)
    t.add({"type": "something-else", "timestamp": "2026-12-17T16:09:00.000Z", "message": {"role": "user",
                                                                                         "content": "ignored type"}})


def unicode_prompts(t, w):
    t.user("Ajuste o relatório 日本語 and emoji \U0001F680 with @path/to/file.md and user@example.test", at("10:00:00"))
    t.assistant("Feito: resumo com acentuação @@ e ＠", at("10:01:00"))


def cwd_first_wins(t, w):
    t.user("one", at("10:00:00"), cwd=w.make_repo("alpha"), branch="b1")
    t.user("two", at("10:01:00"), cwd=w.make_repo("beta"), branch="b2")
    t.user("three", at("10:02:00"), cwd="", branch=5)


def cwd_missing(t, w):
    t.user("no cwd here", at("10:00:00"), cwd=OMIT, branch=OMIT)


def cwd_nonexistent(t, w):
    t.user("gone", at("10:00:00"), cwd="/nonexistent/synthetic/dir")


def cwd_plain_dir(t, w):
    t.user("plain", at("10:00:00"), cwd=w.make_plain_dir("plain"))


def cwd_subdirectory(t, w):
    sub = os.path.join(w.make_repo("alpha"), "src", "deep")
    os.makedirs(sub, exist_ok=True)
    t.user("deep", at("10:00:00"), cwd=sub)


def big_transcript(t, w):
    for number in range(1500):
        minute = number // 60
        second = number % 60
        t.user(f"Prompt number {number}", at(f"{9 + minute // 60:02d}:{minute % 60:02d}:{second:02d}"))
        t.assistant(f"Reply {number}", at(f"{9 + minute // 60:02d}:{minute % 60:02d}:{second:02d}"))


def one_week_cases(w):
    """A session of one day each, by default a day of the week that closes on F2."""
    repo = w.make_repo("alpha")
    cases = [
        Case("work-basic", work_basic, dict(
            kind="work", prompt_count=1, prompts=["Fix the login redirect for PROJ-123"], files_edited=3,
            jira_keys=["DEF-9", "PROJ-123"], mr_urls=[MR1], commits=["Fix login redirect"], branch="feature-x",
            repo="alpha", cwd=repo, start="2026-12-17T10:00:00.000-06:00", end="2026-12-17T10:05:00.000-06:00",
            last_assistant_text=f"Opened {MR1} for review (PROJ-123, DEF-9).",
            session_id="work-basic", project_dir="-work-alpha", goal=None)),
        Case("sidechain", sidechain, dict(
            kind="work", prompt_count=1, prompts=["Main question"], files_edited=0, jira_keys=[], mr_urls=[],
            commits=[], branch="feature-x", cwd=repo, last_assistant_text="Main answer",
            start="2026-12-17T10:00:00.000-06:00", end="2026-12-17T10:30:00.000-06:00")),
        Case("compaction", compaction, dict(
            kind="work", prompt_count=2, prompts=["Real question for AAA-1", "Another real question"],
            jira_keys=["AAA-1"])),
        Case("wrapper-noise", wrapper_noise, dict(
            kind="work", prompt_count=2, jira_keys=[],
            prompts=["<div>this is a real prompt, not a wrapper</div>", "padded real prompt"])),
        Case("goal-wrapper", goal_wrapper, dict(
            kind="work", goal="Ship the exporter", prompt_count=2,
            prompts=["Ship the exporter", "Then look at the tests"])),
        Case("goal-raw", goal_raw, dict(kind="work", goal="Raw goal text", prompt_count=1, prompts=["Raw goal text"])),
        Case("goal-empty-args", goal_only_empty_args, dict(
            kind="empty", goal=None, prompt_count=0, prompts=[])),
        Case("goal-multiple", goal_multiple, dict(
            kind="work", goal="Second goal", prompt_count=2, prompts=["First goal", "Second goal"],)),
        Case("goal-long", goal_long, dict(kind="work", goal="G" * 400, prompts=["G" * 300], prompt_count=1)),
        # `goal` and `prompts` are cut, but keys and the report marker are looked for in the full text
        Case("goal-long-key-after-cut", goal_long_key_after_cut, dict(
            kind="work", goal="x" * 400, prompts=["x" * 300], prompt_count=1, jira_keys=["PROJ-9"])),
        Case("goal-long-marker-after-cut", goal_long_marker_after_cut, dict(
            kind="report", goal="x" * 400, prompts=["x" * 300], prompt_count=1)),
        Case("many-prompts", many_prompts, dict(
            kind="work", prompt_count=7, jira_keys=["LAST-77"])),
        Case("jira-keys", jira_keys, dict(kind="work", jira_keys=["ABC-12", "DEF-7", "X9Y-42"])),
        Case("mr-urls", mr_urls, dict(
            kind="work", mr_urls=[MR2, MR1, "https://git.example.test/c/d/-/merge_requests/9"])),
        Case("commits", commits, dict(
            kind="work", commits=["First subject", "Second subject", "Third subject"])),
        Case("report-typed", report_typed, dict(kind="report", prompt_count=1)),
        Case("report-wrapper", report_wrapper, dict(kind="report", prompt_count=0)),
        Case("report-marker", report_marker, dict(kind="report", prompt_count=1)),
        Case("marker-not-first", marker_not_first, dict(kind="work", prompt_count=2)),
        Case("skill-plain", skill_tool("weekly-report"), dict(kind="report")),
        Case("skill-qualified", skill_tool("tools:weekly-report"), dict(kind="report")),
        ] + [
        Case("skill-lookalike-" + name.replace(":", "-"), skill_tool(name), dict(kind="work", prompt_count=1))
        for name in REPORT_LOOKALIKE_SKILLS
    ] + [
        Case("bash-digest", bash_tool("worklog digest --week last --json"), dict(kind="report")),
        Case("bash-report", bash_tool("/some/where/worklog report --week last"), dict(kind="report")),
        Case("bash-save", bash_tool("worklog save --draft --week 2026-12-18 <<'EOF'\n- x\nEOF"), dict(kind="report")),
        Case("bash-lookalike-digestion", bash_tool("worklog digestion"), dict(kind="work")),
        Case("bash-lookalike-reports", bash_tool("worklog reports list"), dict(kind="work")),
        Case("skill-with-edit", skill_tool("weekly-report", with_edit), dict(kind="work", files_edited=1)),
        Case("skill-with-commit", skill_tool("weekly-report", with_commit), dict(kind="work")),
        Case("skill-with-agent", skill_tool("weekly-report", with_agent), dict(kind="work")),
        Case("skill-with-task", skill_tool("weekly-report", with_task), dict(kind="work")),
        Case("skill-with-mr-url", skill_tool("weekly-report", with_mr_url), dict(kind="report")),
        Case("report-only-in-sidechain", report_in_sidechain, dict(kind="work", prompt_count=1)),
        Case("empty-metadata-only", empty_metadata_only, dict(
            kind="empty", prompt_count=0, start="2026-12-17T10:00:00.000-06:00", end="2026-12-17T10:05:00.000-06:00")),
        Case("empty-commands-only", empty_commands_only, dict(kind="empty")),
        Case("empty-assistant-only", empty_assistant_only, dict(kind="empty", last_assistant_text="I did something")),
        Case("output-no-prompt-edit", output_without_prompt_edit, dict(kind="work", prompts=[], prompt_count=0,
                                                                        files_edited=1)),
        Case("output-no-prompt-commit", output_without_prompt_commit, dict(kind="work", prompts=[],
                                                                            commits=["Skill driven commit"])),
        Case("output-no-prompt-mr", output_without_prompt_mr, dict(kind="work", prompts=[], mr_urls=[MR1])),
        Case("ts-formats", ts_formats, dict(kind="work", prompt_count=5)),
        Case("ts-mixed-unusable", ts_mixed_unusable, dict(kind="work", prompt_count=5)),
        Case("ts-none-at-all", ts_none_at_all, dict(
            kind="work", prompt_count=1, files_edited=1, start="2026-12-20T10:00:00.000-06:00",
            end="2026-12-20T10:00:00.000-06:00"), week=F3),
        Case("malformed-lines", malformed_lines, dict(
            kind="work", prompt_count=2, prompts=["First good prompt", "Second good prompt"])),
        Case("content-shapes", content_shapes, dict(
            kind="work", prompt_count=4, prompts=["string content", "block one", "block two", "single block prompt"],
            commits=["Plain result commit", "Block result commit"], last_assistant_text="plain assistant")),
        Case("unicode", unicode_prompts, dict(
            kind="work", prompts=["Ajuste o relatório 日本語 and emoji \U0001F680 with @path/to/file.md and "
                                  "user@example.test"], last_assistant_text="Feito: resumo com acentuação @@ e ＠")),
        Case("cwd-first-wins", cwd_first_wins, dict(cwd=w.make_repo("alpha"), repo="alpha", branch="b2")),
        Case("cwd-missing", cwd_missing, dict(cwd=None, repo=None, branch=None)),
        Case("cwd-nonexistent", cwd_nonexistent, dict(cwd="/nonexistent/synthetic/dir", repo=None)),
        Case("cwd-plain-dir", cwd_plain_dir, dict(repo=None, cwd=w.make_plain_dir("plain"))),
        Case("cwd-subdirectory", cwd_subdirectory, dict(repo="alpha")),
        Case("scratch-project-dir", goal_raw, dict(kind="work", project_dir="-private-tmp-run"),
             project="-private-tmp-run"),
        Case("big-transcript", big_transcript, dict(kind="work", prompt_count=1500)),
    ]
    return cases


def two_prompts_at_boundary(t, w):
    t.user("before the close", "2026-12-18T16:59:59.999")
    t.user("exactly at the close", "2026-12-18T17:00:00.000")
    t.user("after the close", "2026-12-18T17:00:00.001")
    t.user("exactly at the opening", "2026-12-11T17:00:00.000")  # belongs to the window that closed on 12-11


def opening_boundary(t, w):
    t.user("at the previous close", "2026-12-11T17:00:00.000")
    t.user("just after the previous close", "2026-12-11T17:00:00.001")


def three_windows_with_gap(t, w):
    t.user("early window", stamp(W1))
    t.edit("/work/alpha/a.py", stamp(W1, "10:05:00"))
    t.user("late window", stamp(W3))
    t.assistant("late answer", stamp(W3, "10:05:00"))


def untimestamped_entries(t, w):
    t.user("week one prompt", stamp(W2))
    t.assistant("week one reply without a timestamp", None)
    t.user("week two prompt", stamp(W3))
    t.tool_result(commit_output("main", "abc1234", "Commit without a timestamp"), None)
    t.edit("/work/alpha/b.py", None)
    t.assistant("week two reply without a timestamp", None)


def leading_untimestamped(t, w):
    t.user("early prompt without a timestamp", None)
    t.edit("/work/alpha/early.py", None)
    t.user("first timestamped prompt", stamp(W3))


def sidechain_in_later_window(t, w):
    t.user("main work", stamp(W2))
    t.user("sidechain in the next window", stamp(W3), isSidechain=True)
    t.edit("/work/alpha/side.py", stamp(W3, "10:01:00"), isSidechain=True)


def goal_and_branch_per_window(t, w):
    t.command("goal", "Ship the exporter", stamp(W1), branch="branch-one")
    t.user("start", stamp(W1, "10:01:00"), branch="branch-one")
    t.user("continue in week two", stamp(W2), branch=OMIT)
    t.user("week three", stamp(W3), branch="branch-three")
    t.user("week three again", stamp(W3, "11:00:00"), branch="branch-three-b")


def facts_per_window(t, w):
    t.user("Work on ABC-1", stamp(W1))
    t.tool_result(commit_output("main", "abc1234", "Window one commit"), stamp(W1, "10:01:00"))
    t.assistant("Window one done, see " + MR, stamp(W1, "10:02:00"))
    t.user("Work on DEF-2", stamp(W2))
    t.edit("/work/alpha/one.py", stamp(W2, "10:01:00"))
    t.edit("/work/alpha/two.py", stamp(W2, "10:02:00"))
    t.edit("/work/alpha/one.py", stamp(W2, "10:03:00"))
    t.assistant("Window two done", stamp(W2, "10:04:00"))


def report_first_then_work(t, w):
    t.user("/weekly-report last", stamp(W1))
    t.assistant("- bullet", stamp(W1, "10:01:00"))
    t.user("now implement the exporter", stamp(W2))
    t.edit("/work/alpha/x.py", stamp(W2, "10:01:00"))


def work_then_report_then_edits(t, w):
    t.user("start the work", stamp(W1))
    t.edit("/work/alpha/a.py", stamp(W1, "10:01:00"))
    t.user("/weekly-report", stamp(W2))
    t.edit("/work/alpha/b.py", stamp(W2, "10:01:00"))
    t.tool_result(commit_output("main", "abc1234", "Commit after the report command"), stamp(W2, "10:02:00"))


def later_window_report_only(form):
    def build(t, w):
        t.user("do some work", stamp(W1))
        t.edit("/work/alpha/a.py", stamp(W1, "10:01:00"))
        if form == "typed":
            t.user("/weekly-report", stamp(W2))
        elif form == "wrapper":
            t.command("weekly-report", "", stamp(W2))
        else:
            t.user("[worklog-report-job]\nYou are running non-interactively.", stamp(W2))
        t.assistant("- bullet", stamp(W2, "10:01:00"))
    return build


def later_window_report_with(extra):
    def build(t, w):
        t.user("do some work", stamp(W1))
        t.edit("/work/alpha/a.py", stamp(W1, "10:01:00"))
        t.user("[worklog-report-job]\nYou are running non-interactively.", stamp(W2))
        if extra == "mr":
            t.tool_result("see " + MR, stamp(W2, "10:01:00"))
        elif extra == "agent":
            t.tool_use("Agent", {"prompt": "x"}, stamp(W2, "10:01:00"))
        elif extra == "commit":
            t.tool_result(commit_output("main", "abc1234", "Commit"), stamp(W2, "10:01:00"))
        elif extra == "edit":
            t.edit("/work/alpha/b.py", stamp(W2, "10:01:00"))
    return build


def later_window_wrapper_with_agent(t, w):
    t.user("do some work", stamp(W1))
    t.command("weekly-report", "", stamp(W2))
    t.tool_use("Task", {"prompt": "x"}, stamp(W2, "10:01:00"))


def model_command_does_not_hold_input(t, w):
    t.command("model", "opus", stamp(W1))
    t.user("/weekly-report", stamp(W2))
    t.edit("/work/alpha/b.py", stamp(W2, "10:01:00"))


def empty_windows(t, w):
    t.user("real work", stamp(W1))
    t.edit("/work/alpha/a.py", stamp(W1, "10:01:00"))
    t.command("model", "opus", stamp(W2))
    t.assistant("only assistant text", stamp(W3))


def ran_report_skill_in_later_window(t, w):
    t.user("real work", stamp(W1))
    t.edit("/work/alpha/a.py", stamp(W1, "10:01:00"))
    t.user("prepare my Wednesday update", stamp(W2))
    t.tool_use("Skill", {"skill": "weekly-report"}, stamp(W2, "10:00:30"))
    t.tool_use("Bash", {"command": "worklog digest --json"}, stamp(W2, "10:00:40"))
    t.assistant("- bullet", stamp(W2, "10:01:00"))


def attachments_only_first_segment(t, w):
    t.metadata("attachment", stamp(W1))
    t.assistant("assistant text only", stamp(W1, "10:01:00"))
    t.user("/weekly-report", stamp(W2))
    t.edit("/work/alpha/b.py", stamp(W2, "10:01:00"))


SEVERAL_WEEKS = [
    SegmentCase("boundary-two-prompts", two_prompts_at_boundary, [F1, F2, F3], {
        F1: dict(prompts=["exactly at the opening"], prompt_count=1),
        F2: dict(prompts=["before the close", "exactly at the close"], prompt_count=2),
        F3: dict(prompts=["after the close"], prompt_count=1)}),
    SegmentCase("opening-boundary", opening_boundary, [F1, F2], {
        F1: dict(prompts=["at the previous close"]), F2: dict(prompts=["just after the previous close"])}),
    SegmentCase("three-windows-gap", three_windows_with_gap, [F1, F3], {
        F1: dict(kind="work", files_edited=1, prompts=["early window"]),
        F3: dict(kind="work", files_edited=0, prompts=["late window"], last_assistant_text="late answer")}),
    SegmentCase("untimestamped-entries", untimestamped_entries, [F2, F3], {
        F2: dict(prompt_count=1, last_assistant_text="week one reply without a timestamp", commits=[],
                 files_edited=0),
        F3: dict(prompt_count=1, commits=["Commit without a timestamp"], files_edited=1,
                 last_assistant_text="week two reply without a timestamp")}),
    SegmentCase("leading-untimestamped", leading_untimestamped, [F3], {
        F3: dict(prompt_count=2, prompts=["early prompt without a timestamp", "first timestamped prompt"],
                 files_edited=1)}),
    SegmentCase("sidechain-later-window", sidechain_in_later_window, [F2], {
        F2: dict(prompts=["main work"], files_edited=0)}),
    SegmentCase("goal-and-branch-per-window", goal_and_branch_per_window, [F1, F2, F3], {
        F1: dict(goal="Ship the exporter", branch="branch-one", prompt_count=2),
        # A week whose entries name no branch shows the last one of the whole session, here of a later week.
        F2: dict(goal=None, branch="branch-three-b", prompt_count=1),
        F3: dict(goal=None, branch="branch-three-b", prompt_count=2)}),
    SegmentCase("facts-per-window", facts_per_window, [F1, F2], {
        F1: dict(jira_keys=["ABC-1"], commits=["Window one commit"], mr_urls=[MR], files_edited=0,
                 last_assistant_text="Window one done, see " + MR),
        F2: dict(jira_keys=["DEF-2"], commits=[], mr_urls=[], files_edited=2,
                 last_assistant_text="Window two done")}),
    SegmentCase("report-first-then-work", report_first_then_work, [F1, F2], {
        F1: dict(kind="report"), F2: dict(kind="work", files_edited=1)}, kind="report"),
    SegmentCase("work-then-report-then-edits", work_then_report_then_edits, [F1, F2], {
        F1: dict(kind="work"), F2: dict(kind="work", files_edited=1, commits=["Commit after the report command"])},
        kind="work"),
    SegmentCase("later-report-typed", later_window_report_only("typed"), [F1, F2], {
        F1: dict(kind="work"), F2: dict(kind="report")}, kind="work"),
    SegmentCase("later-report-wrapper", later_window_report_only("wrapper"), [F1, F2], {
        F1: dict(kind="work"), F2: dict(kind="report")}, kind="work"),
    SegmentCase("later-report-marker", later_window_report_only("marker"), [F1, F2], {
        F1: dict(kind="work"), F2: dict(kind="report")}, kind="work"),
    SegmentCase("later-report-with-mr-url", later_window_report_with("mr"), [F1, F2], {
        F1: dict(kind="work"), F2: dict(kind="work", mr_urls=[MR])}),
    SegmentCase("later-report-with-agent", later_window_report_with("agent"), [F1, F2], {
        F1: dict(kind="work"), F2: dict(kind="work")}),
    SegmentCase("later-report-with-commit", later_window_report_with("commit"), [F1, F2], {
        F1: dict(kind="work"), F2: dict(kind="work", commits=["Commit"])}),
    SegmentCase("later-report-with-edit", later_window_report_with("edit"), [F1, F2], {
        F1: dict(kind="work"), F2: dict(kind="work", files_edited=1)}),
    SegmentCase("later-wrapper-with-subagent", later_window_wrapper_with_agent, [F1, F2], {F1: dict(kind="work")}),
    SegmentCase("model-command-holds-no-input", model_command_does_not_hold_input, [F1, F2], {
        F2: dict(kind="report", files_edited=1)}, kind="report"),
    SegmentCase("empty-windows", empty_windows, [F1, F2, F3], {
        F1: dict(kind="work"), F2: dict(kind="empty", prompt_count=0), F3: dict(kind="empty", prompt_count=0)}),
    SegmentCase("ran-report-skill-later", ran_report_skill_in_later_window, [F1, F2], {
        F1: dict(kind="work"), F2: dict(kind="report")}),
    SegmentCase("attachments-only-first-segment", attachments_only_first_segment, [F1, F2], {
        F2: dict(kind="report", files_edited=1)}, kind="report"),
]


def version_dependent(text):
    """Python 3.11 and later read these timestamps; Python 3.9 rejects them, so the entry joins the one before it."""
    def build(t, w):
        t.user("window one", stamp(W1))
        t.user("version dependent", Raw(text))
        t.user("window two", stamp(W2, "11:00:00"))
    return build


VERSION_DEPENDENT = [
    SegmentCase("offset-without-colon", version_dependent("2026-12-17T16:00:00+0000"), [F1, F2], {F1: {}, F2: {}}),
    SegmentCase("basic-format", version_dependent("20261217T160000Z"), [F1, F2], {F1: {}, F2: {}}),
]


def all_cases(w):
    return one_week_cases(w) + SEVERAL_WEEKS + VERSION_DEPENDENT


def plant(w, cases):
    """Write the transcript of every case."""
    for case in cases:
        t = w.transcript(cwd=w.make_repo("alpha"), branch="feature-x", session=case.name)
        case.build(t, w)
        w.add_transcript(case.project, case.name, t, case.mtime)
