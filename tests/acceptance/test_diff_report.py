"""The scheduled report of one week and its model run, against the frozen CLI.

The model is a fake shell program that records its arguments, standard input, environment and working directory in
a capture directory and answers as the test says. No real model is ever called. The plugin must give the fake the
same argument vector, input, environment and working directory as the frozen CLI, write the same files, log the same
lines and exit with the same status. `World.closed_week` plants the report of the week before, so the plugin's span is
the week that the frozen CLI reports; see `compare_jobs` in wl_acc_support.py. Three differences are intended. Without
CLAUDE_HOME the rules come from the plugin's own skills/weekly-report, not from ~/.claude; those expectations are
literal. And the plugin prints the path of a report that it wrote and logs the path of the digest that a failed model
run left; see `assert_same_jobs`.
"""

import os
import random
import shutil
import unittest

from test_diff_digest import plant_random_sessions
from wl_acc_catalog import all_cases, plant
from wl_acc_support import (AcceptanceCase, FRIDAYS, SKILL_NAME, SKILL_TEXT, Step, UNSTARTABLE_PROGRAM,
                            catch_up_twin, copy_root, forget_store, interpreter_launch, plugin_cli, plugin_launch,
                            read_file, reference_launch, write_file)

MARKER = "[worklog-report-job]"
LAST, PREV = FRIDAYS["last"], FRIDAYS["prev"]
HOME_RULES, PLUGIN_RULES = "RULES-IN-HOME", "RULES-IN-PLUGIN"  # markers: which copy of the rules reached the model
LINK_RULES, CONFIGURED_RULES = "RULES-BESIDE-THE-SYMLINK", "RULES-IN-CLAUDE-HOME"
ALL_RULES = (HOME_RULES, PLUGIN_RULES, LINK_RULES, CONFIGURED_RULES)
UNCONFIGURED = (("unset", None), ("empty", ""))  # values of CLAUDE_HOME that select the default
STAND_IN = "＠"  # what the frozen CLI puts in place of "@"; the plugin must use the same


def point_fake_at_shared_capture(w, path):
    """A copy of the fake model that keeps its capture files in the shared capture directory."""
    w.install_fake_model(path)
    content = read_file(path).replace('cap="$(CDPATH= cd "$(dirname "$0")/.." && pwd)/capture"', f'cap="{w.capture}"')
    write_file(path, content, 0o755)


def reply(w, stdout=None, stderr=None, status=None):
    """Set the fake model's answer for every call; anything not given goes back to the default (one bullet)."""
    for name in os.listdir(w.capture):
        if name.startswith("reply."):
            os.remove(os.path.join(w.capture, name))
    w.set_reply(stdout=stdout, stderr=stderr, status=status)


def new_reports(names):
    """The names of report files without the one of the week before, which every world here starts with."""
    return [name for name in names if name != PREV + ".md"]


def add_work(w):
    """The report of the week before, sessions for the week that closed on 2026-12-18, one outside it, and noise that
    must not be reported."""
    w.closed_week()
    repo = w.make_repo("alpha")
    a = w.transcript(cwd=repo, branch="feature-x", session="rep-a")
    a.user("Fix the export in @src/app.py and tell dev@example.test about PROJ-101", "2026-12-17T10:00:00")
    a.edit("/work/alpha/app.py", "2026-12-17T10:05:00")
    a.assistant("Fixed it, see @notes and https://git.example.test/g/p/-/merge_requests/5", "2026-12-17T10:30:00")
    w.add_transcript("-work-alpha", "rep-a", a, "2026-12-20T10:00:00")
    b = w.transcript(cwd=w.make_repo("beta"), branch="main", session="rep-b")
    b.user("Add the scheduler @@ tests", "2026-12-16T14:00:00")
    b.edit("/work/beta/s.py", "2026-12-16T14:10:00")
    w.add_transcript("-work-beta", "rep-b", b, "2026-12-20T10:00:00")
    old = w.transcript(cwd=repo, session="rep-old")
    old.user("Work from the week before", "2026-12-09T10:00:00")
    old.edit("/work/alpha/old.py", "2026-12-09T10:05:00")
    w.add_transcript("-work-alpha", "rep-old", old, "2026-12-20T10:00:00")
    scratch = w.transcript(cwd=repo, session="rep-scratch")
    scratch.user("Scratch run", "2026-12-17T11:00:00")
    scratch.edit("/work/alpha/s.py", "2026-12-17T11:05:00")
    w.add_transcript("-private-tmp-run", "rep-scratch", scratch, "2026-12-20T10:00:00")
    rep = w.transcript(cwd=repo, session="rep-report")
    rep.user("/weekly-report last", "2026-12-17T12:00:00")
    w.add_transcript("-work-alpha", "rep-report", rep, "2026-12-20T10:00:00")


def similar_except_at(original, converted):
    """True when `converted` equals `original` with each "@" replaced by one other character, nothing else changed."""
    return len(original) == len(converted) and all(
        (c != "@") if o == "@" else (c == o) for o, c in zip(original, converted))


def install_marked_rules(w, skill_dir, marker):
    """The usual synthetic rules plus `marker`, once in SKILL.md and once in a reference file."""
    w.install_skill(SKILL_TEXT + f"\n{marker}\n", skill_dir=skill_dir)
    write_file(os.path.join(skill_dir, "references", "c-origin.md"), marker + "\n")


def relocated_plugin(w, marker):
    """A copy of the plugin whose skills/weekly-report holds marked rules, or does not exist when `marker` is None.
    Returns (entry point, rules directory)."""
    entry, root = copy_root(plugin_cli(), os.path.join(w.base, "installed"))
    rules_dir = os.path.join(root, "skills", SKILL_NAME)
    if os.path.isdir(rules_dir):
        shutil.rmtree(rules_dir)
    if marker:
        install_marked_rules(w, rules_dir, marker)
    return entry, rules_dir


def rules_sent(outcome):
    """The markers of the rules that reached the model in its first call."""
    stdin = outcome.model_call(1)["stdin"]
    return [marker for marker in ALL_RULES if marker in stdin]


class ReportDifferential(AcceptanceCase):

    def test_successful_report_framing_model_input_and_idempotence(self):
        w = self.world()
        add_work(w)
        reply(w, stdout="\n\n  - Bullet one for PROJ-101\n- Bullet two\n\n  ")
        steps = [Step("weekly", name="report"), Step("weekly", name="the report exists")]

        def anchors(reference):
            self.assertEqual([reference.status(index) for index in range(2)], [0, 0])
            self.assertEqual(reference.stdout(0) + reference.stdout(1), "")
            final = "- Bullet one for PROJ-101\n- Bullet two\n"
            self.assertEqual(reference.wl_text(f"reports/{LAST}.md"), final)
            self.assertEqual(reference.mode(f"worklog/reports/{LAST}.md"), 0o600)
            self.assertEqual([r.after["model_calls"] for r in reference.results], [1, 1])
            self.assertEqual(new_reports(reference.reports()), [f"{LAST}.md"])
            call = reference.model_call(1)
            stdin = call["stdin"]
            self.assertEqual(stdin.splitlines()[0], MARKER)
            self.assertNotIn("@", stdin, "no ASCII @ may reach the model")
            self.assertFalse([arg for arg in call["argv"] if "@" in arg])
            self.assertIn(f"Work digest for the week closing Friday {LAST}", stdin)
            self.assertIn("src/app.py and tell dev", stdin)
            self.assertIn("Synthetic report rules", stdin)
            self.assertNotIn("name: weekly-report", stdin, "the frontmatter is not part of the rules")
            self.assertIn("## references/a-first.md", stdin)
            self.assertLess(stdin.index("## references/a-first.md"), stdin.index("## references/b-second.md"))
            self.assertNotIn("not markdown", stdin)
            self.assertNotIn("nested, must be ignored", stdin)
            self.assertEqual(os.path.realpath(call["cwd"]), os.path.realpath(w.worklog))
            self.assertIn("PROJ-101", stdin)
            self.assertNotIn("Work from the week before", stdin)
            self.assertNotIn("Scratch run", stdin)

        _reference, plugin = self.compare_jobs(w, steps, anchors)
        self.assertEqual([plugin.stdout(0), plugin.stdout(1)],
                         [os.path.join(w.worklog, "reports", LAST + ".md") + "\n", ""], "only a new report is named")

    def test_the_model_gets_the_same_prompt_for_a_varied_week(self):
        """Every kind of session of wl_acc_catalog.py, and seeded random ones, in the week of the scheduled report."""
        def catalog(w):
            plant(w, all_cases(w))

        def random_weeks(w):
            plant_random_sessions(w, random.Random(4), "2026-12-04T17:00:00", 21, 24)

        for name, build in (("catalog", catalog), ("random", random_weeks)):
            with self.subTest(sessions=name):
                w = self.world()
                w.closed_week()
                build(w)

                def anchors(reference):
                    self.assert_ok(reference)
                    self.assertGreater(reference.model_call(1)["stdin"].count("prompts, "), 5, "sessions in the prompt")

                self.compare_jobs(w, [Step("weekly", now="2026-12-19T10:00:00")], anchors)

    def test_failed_model_runs_keep_a_digest_log_the_reason_and_retry(self):
        w = self.world()
        add_work(w)
        original_skill = os.path.join(w.skill_dir, "SKILL.md")
        skill_text = read_file(original_skill)
        broken = os.path.join(w.run, "bin", "not-executable")
        write_file(broken, "#!/bin/sh\nexit 0\n", 0o644)
        failing = [
            ("stderr reason", dict(status=3, stderr="boom\nlast stderr line\n\n\n"), {},
             "model exited with status 3: last stderr line"),
            ("stdout reason", dict(status=1, stdout="- partial\nSpend limit reached\n"), {},
             "model exited with status 1: Spend limit reached"),
            ("no reason", dict(status=1), {}, "model exited with status 1:"),
            ("reason cut at 200", dict(status=2, stderr="x" * 300 + "\n"), {},
             "model exited with status 2: " + "x" * 200),
            ("empty output", dict(status=0, stdout=""), {}, "there is no report text"),
            ("blank output", dict(status=0, stdout="  \n\n"), {}, "there is no report text"),
            ("prose only", dict(status=0, stdout="I cannot help with that request.\n"), {},
             "the text has no Markdown bullet line, so it is not a report"),
            ("bullet without space", dict(status=0, stdout="-not a bullet\n*neither\n"), {},
             "the text has no Markdown bullet line, so it is not a report"),
            ("missing binary", dict(), {"WORKLOG_CLAUDE_BIN": os.path.join(w.run, "bin", "nowhere")},
             "model run failed:"),
            ("binary not executable", dict(), {"WORKLOG_CLAUDE_BIN": broken}, "model run failed:"),
        ]
        steps = []
        for name, answer, env, _message in failing:
            steps.append(Step("weekly", env=env, name=name, before=lambda answer=answer: reply(w, **answer)))

        def remove_skill():
            os.remove(original_skill)

        def restore_skill():
            write_file(original_skill, skill_text)

        steps.append(Step("weekly", before=remove_skill, name="missing skill"))
        steps.append(Step("weekly", name="skill back, success with star bullets",
                          before=lambda: (restore_skill(), reply(w, stdout="* Starred bullet\n"))))

        def anchors(reference):
            log = reference.log()
            expected_calls = 0
            for index, (name, _answer, env, message) in enumerate(failing):
                with self.subTest(anchor=name):
                    self.assertEqual(reference.status(index), 1)
                    self.assertEqual(reference.stdout(index), "", "the CLI prints nothing, even on failure")
                    expected_calls += 0 if env else 1
                    after = reference.results[index].after
                    self.assertEqual(new_reports(after["reports"]), [f"{LAST}.digest.md"], "a digest, no report")
                    self.assertEqual(after["model_calls"], expected_calls)
            failures = [line for line in log if f"report for {LAST} failed:" in line]
            for line, (name, _answer, _env, message) in zip(failures, failing):
                self.assertTrue(line.split(" ", 1)[1].startswith(f"report for {LAST} failed: " + message), (name, line))
            self.assertEqual(len(failures), 12 - 1, "one logged line per failed run (ten model failures and a skill)")
            self.assertIn("weekly-report skill is unreadable", failures[-1])
            self.assertEqual(reference.results[10].after["model_calls"], expected_calls, "no skill, no model call")
            self.assertEqual(reference.status(11), 0)
            self.assertEqual(reference.wl_text(f"reports/{LAST}.md"), "* Starred bullet\n")
            self.assertIn("@src/app.py", reference.wl_text(f"reports/{LAST}.digest.md"),
                          "the fallback digest keeps the original text")
            self.assertTrue(
                reference.wl_text(f"reports/{LAST}.digest.md").startswith("Work digest for the week closing"))
            self.assertEqual(reference.mode(f"worklog/reports/{LAST}.digest.md"), 0o600)

        self.compare_jobs(w, steps, anchors)

    def test_a_week_without_work_needs_neither_model_nor_skill(self):
        w = self.world(skill=False)
        w.closed_week()

        def anchors(reference):
            self.assert_ok(reference)
            self.assertEqual(reference.wl_text(f"reports/{LAST}.md"),
                             "Week of 2026-12-11 to 2026-12-18\n\nNo work sessions were recorded in this period.\n")
            self.assertEqual(reference.model_calls(), 0)

        self.compare_jobs(w, [Step("weekly")], anchors)

    def test_a_failed_then_retried_week(self):
        w = self.world()
        add_work(w)
        steps = [
            Step("weekly", before=lambda: reply(w, status=1, stderr="down\n"), name="first slot fails"),
            Step("weekly", before=lambda: reply(w, status=1, stderr="still down\n"), name="retry fails too"),
            Step("weekly", before=lambda: reply(w, stdout="- Back up\n"), name="retry succeeds"),
            Step("weekly", before=lambda: reply(w, stdout="- Never used\n"), name="done: no call"),
        ]

        def anchors(reference):
            self.assertEqual([reference.status(i) for i in range(4)], [1, 1, 0, 0])
            self.assertEqual([r.after["model_calls"] for r in reference.results], [1, 2, 3, 3])
            self.assertEqual(reference.wl_text(f"reports/{LAST}.md"), "- Back up\n")
            self.assertTrue(reference.wl_exists(f"reports/{LAST}.digest.md"),
                            "the fallback digest is never deleted, even after a later success")

        self.compare_jobs(w, steps, anchors)

    def test_prompt_keeps_every_input_at_sign_out_of_the_model_text(self):
        """Every @ in what the child receives is replaced; the fallback digest keeps it."""
        w = self.world()
        add_work(w)
        skill = os.path.join(w.skill_dir, "SKILL.md")
        write_file(skill, "---\nname: weekly-report\n---\nRules with @ and @@ and a@b and ＠ already here.\n")
        write_file(os.path.join(w.skill_dir, "references", "a-first.md"), "@leading and trailing@\n")
        steps = [Step("weekly", name="fails", before=lambda: reply(w, status=1)),
                 Step("weekly", name="works", before=lambda: reply(w))]

        def anchors(reference):
            self.assertEqual([reference.status(0), reference.status(1)], [1, 0])
            stdin = reference.model_call(1)["stdin"]
            self.assertNotIn("@", stdin)
            self.assertEqual(stdin.splitlines()[0], MARKER)
            self.assertIn("Rules with", stdin)
            self.assertEqual(sum(1 for ch in stdin if ch == STAND_IN) >= 6, True)
            kept = reference.wl_text(f"reports/{LAST}.digest.md")
            self.assertIn("@src/app.py", kept)
            self.assertIn("dev@example.test", kept)

        self.compare_jobs(w, steps, anchors)

    def test_without_a_configured_model_program_the_report_fails_and_nothing_is_started(self):
        """Neither WORKLOG_CLAUDE_BIN nor a program saved by `install`: a `claude` on PATH or where the original tool
        kept its own is not started. Not compared, because the frozen CLI has that default."""
        w = self.world(model=False)
        add_work(w)
        directory = os.path.join(w.run, "pathbin")
        for path in (os.path.join(directory, "claude"),
                     os.path.join(w.home, ".model-wrapper", "local", "bin", "claude"),
                     os.path.join(w.home, ".model-wrapper", "bin", "claude"),
                     os.path.join(w.home, ".local", "bin", "claude")):
            write_file(path, f'#!/bin/sh\necho "$0" >> "{w.capture}/started"\necho "- Decoy"\n', 0o755)
        for name, value in UNCONFIGURED:
            with self.subTest(variable=name):
                env = {"WORKLOG_CLAUDE_BIN": value, "PATH": directory + os.pathsep + w.tools_dir()}
                plugin = w.execute(plugin_launch(), [Step("weekly", env=env), Step("report", env=env)])
                self.assertEqual([plugin.status(0), plugin.status(1)], [1, 1])
                self.assertEqual((plugin.stdout(0), plugin.stderr(0), plugin.stdout(1)), ("", "", ""))
                self.assertFalse(plugin.exists("capture/started"), "a program that nobody configured was started")
                self.assertEqual(new_reports(plugin.reports()),
                                 [f"{LAST}.digest.md", f"{FRIDAYS['next']}.draft.digest.md"])
                self.assertIn("PROJ-101", plugin.wl_text(f"reports/{LAST}.digest.md"))
                for text in ("\n".join(plugin.log()), plugin.stderr(1)):
                    self.assertIn("worklog install", text)
                    self.assertIn("WORKLOG_CLAUDE_BIN", text)

    def test_binary_and_data_paths_expand_the_home_directory_and_relative_paths(self):
        w = self.world(model=False)
        add_work(w)
        point_fake_at_shared_capture(w, os.path.join(w.home, "model", "claude"))
        env = {"WORKLOG_CLAUDE_BIN": "~/model/claude", "WORKLOG_HOME": "~/data/wl"}
        write_file(os.path.join(w.home, "data", "wl", "reports", PREV + ".md"), "- The week before.\n")

        def anchors(reference):
            self.assertEqual(reference.status(0), 0, reference.stderr(0))
            self.assertEqual(reference.model_calls(), 1)
            self.assertTrue(reference.exists(f"home/data/wl/reports/{LAST}.md"))

        self.compare_jobs(w, [Step("weekly", env=env)], anchors)

        relative = w.execute(plugin_launch(), [Step("digest", "--json", env={"WORKLOG_HOME": "rel/data"})])
        self.assertEqual(relative.json_out()["report_path"],
                         os.path.join(w.cwd, "rel", "data", "reports", FRIDAYS["next"] + ".draft.md"))

    def test_default_locations_when_nothing_is_configured(self):
        """No WORKLOG_HOME and no CLAUDE_HOME: data in ~/.local/share/worklog, transcripts in ~/.claude/projects,
        and the report rules of the plugin itself."""
        w = self.world(skill=False)
        transcript = w.transcript(cwd=w.make_repo("alpha"), session="home-default")
        transcript.user("Work under the default locations", "2026-12-17T10:00:00")
        transcript.edit("/work/alpha/x.py", "2026-12-17T10:01:00")
        write_file(os.path.join(w.home, ".claude", "projects", "-work-alpha", "home-default.jsonl"),
                   transcript.render(), 0o600, w.epoch("2026-12-20T10:00:00"))
        install_marked_rules(w, os.path.join(w.home, ".claude", "skills", SKILL_NAME), HOME_RULES)
        entry, _rules_dir = relocated_plugin(w, PLUGIN_RULES)
        plugin = w.execute(interpreter_launch("plugin", entry),
                           [Step("weekly", env={"WORKLOG_HOME": None, "CLAUDE_HOME": None}, name="report")])
        self.assert_ok(plugin)
        self.assertEqual(plugin.text(f"home/.local/share/worklog/reports/{LAST}.md"),
                         "- Shipped the planned reporting work.\n")
        self.assertIn("Work under the default locations", plugin.model_call(1)["stdin"])
        self.assertEqual(rules_sent(plugin), [PLUGIN_RULES])


class ReportRulesLocation(AcceptanceCase):
    """Where the report rules come from. Every place that is not selected holds rules with a marker of its own."""

    def home_world(self):
        """A world whose transcripts and one set of rules are in ~/.claude, the default without CLAUDE_HOME."""
        w = self.world(skill=False)
        w.claude = os.path.join(w.home, ".claude")
        w.projects = os.path.join(w.claude, "projects")
        w.skill_dir = os.path.join(w.claude, "skills", SKILL_NAME)
        install_marked_rules(w, w.skill_dir, HOME_RULES)
        add_work(w)
        return w

    def assert_same_but_for(self, reference, plugin, path, old, new):
        """The outcomes agree once `old` is read as `new` in the one file where the intended difference shows."""
        entry = reference.tree[path]
        self.assertIn(old, entry.content)
        entry.content = entry.content.replace(old, new)
        self.assert_same_jobs(reference, plugin)

    def test_without_claude_home_the_plugins_own_rules_are_the_only_difference(self):
        w = self.home_world()
        entry, _rules_dir = relocated_plugin(w, PLUGIN_RULES)
        for name, value in UNCONFIGURED:
            with self.subTest(claude_home=name):
                steps = [Step("weekly", env={"CLAUDE_HOME": value}, name="report")]
                reference = w.execute(reference_launch(), [catch_up_twin(step) for step in steps])
                forget_store(reference)
                plugin = w.execute(interpreter_launch("plugin", entry), steps)
                forget_store(plugin)
                self.assert_ok(reference)
                self.assertEqual(rules_sent(reference), [HOME_RULES], "the frozen CLI read ~/.claude")
                self.assertIn("PROJ-101", reference.model_call(1)["stdin"], "transcripts come from ~/.claude/projects")
                self.assertEqual(rules_sent(plugin), [PLUGIN_RULES])
                self.assert_same_but_for(reference, plugin, "capture/call-1.stdin", HOME_RULES, PLUGIN_RULES)

    def test_a_symlink_to_the_entry_point_finds_the_rules_of_its_own_plugin(self):
        w = self.home_world()
        entry, _rules_dir = relocated_plugin(w, PLUGIN_RULES)
        beside = os.path.join(w.base, "linked")
        install_marked_rules(w, os.path.join(beside, "skills", SKILL_NAME), LINK_RULES)
        os.makedirs(os.path.join(beside, "bin"))
        absolute, relative, chain = (os.path.join(beside, "bin", name) for name in ("worklog", "relative", "chain"))
        os.symlink(entry, absolute)
        os.symlink(os.path.relpath(entry, os.path.dirname(relative)), relative)
        os.symlink("worklog", chain)
        for name, link in (("absolute", absolute), ("relative", relative), ("chain", chain)):
            with self.subTest(symlink=name):
                plugin = w.execute(interpreter_launch(name, link),
                                   [Step("weekly", env={"CLAUDE_HOME": None}, name="report")])
                self.assert_ok(plugin)
                self.assertEqual(rules_sent(plugin), [PLUGIN_RULES])

    def test_missing_plugin_rules_fail_without_falling_back_to_the_home_directory(self):
        w = self.home_world()
        entry, rules_dir = relocated_plugin(w, None)
        for name, value in UNCONFIGURED:
            with self.subTest(claude_home=name):
                env = {"CLAUDE_HOME": value}
                plugin = w.execute(interpreter_launch("plugin", entry), [Step("weekly", env=env, name="report")])
                self.assertEqual(plugin.status(), 1, "rules in ~/.claude must not stand in for the plugin's own")
                self.assertEqual(plugin.model_calls(), 0)
                self.assertEqual(new_reports(plugin.reports()), [f"{LAST}.digest.md"])
                self.assertIn(rules_dir, "\n".join(plugin.log()))
                # The frozen CLI fails the same way when its own place, ~/.claude, has no rules.
                steps = [Step("weekly", env=env, name="report", before=lambda: shutil.rmtree(w.skill_dir))]
                reference = w.execute(reference_launch(), [catch_up_twin(step) for step in steps])
                forget_store(reference)
                plugin = w.execute(interpreter_launch("plugin", entry), steps)
                forget_store(plugin)
                self.assert_same_but_for(reference, plugin, "worklog/logs/worklog.log", w.skill_dir, rules_dir)

    def test_a_set_claude_home_is_the_only_source_of_rules(self):
        w = self.home_world()
        install_marked_rules(w, os.path.join(w.home, "configured", "skills", SKILL_NAME), CONFIGURED_RULES)
        os.makedirs(os.path.join(w.home, "no-rules"))
        entry, _rules_dir = relocated_plugin(w, PLUGIN_RULES)
        configured, without_rules = (os.path.join(w.home, name) for name in ("configured", "no-rules"))
        for directory in (configured, without_rules):  # transcripts follow CLAUDE_HOME, so each needs its own
            shutil.copytree(w.projects, os.path.join(directory, "projects"))

        def used(reference):
            self.assert_ok(reference)
            self.assertEqual(rules_sent(reference), [CONFIGURED_RULES])

        def refused(reference):
            self.assertEqual(reference.status(), 1)
            self.assertEqual(reference.model_calls(), 0)
            self.assertEqual(new_reports(reference.reports()), [f"{LAST}.digest.md"])
            self.assertIn(os.path.join(without_rules, "skills", SKILL_NAME), "\n".join(reference.log()))

        for name, value, anchors in (("absolute", configured, used), ("tilde", "~/configured", used),
                                     ("without rules", without_rules, refused)):
            with self.subTest(claude_home=name):
                self.compare_jobs(w, [Step("weekly", env={"CLAUDE_HOME": value}, name="report")], anchors,
                                  plugin=interpreter_launch("plugin", entry))


class NotificationDifferential(AcceptanceCase):
    """Every step takes its PATH from World.notify_env, so no real notification program can be found."""

    READY = f"The report for {LAST} is ready."
    FAILED = f"The report for {LAST} failed; a digest was saved instead."

    def notifying_world(self, *programs):
        w = self.world()
        add_work(w)
        for program in programs:
            w.install_fake_notifier(program)
        return w

    def step(self, w, name, *args, model_status=None, before=None, keep=False, **notify_env):
        """A step whose model answers with a report, or fails with `model_status`. The report that an earlier step
        wrote is removed first, so the job has something to do, unless `keep`."""
        report = os.path.join(w.worklog, "reports", LAST + ".md")

        def prepare():
            if not keep and os.path.exists(report):
                os.remove(report)
            reply(w, stdout="- Done\n", status=model_status)
            if before:
                before()

        return Step(*args, env=w.notify_env(**notify_env), before=prepare, name=name)

    def assert_osascript_calls(self, outcome, messages):
        self.assertEqual(outcome.notification_calls("osascript"),
                         [["-e", f'display notification "{message}" with title "Weekly report"']
                          for message in messages])

    def assert_same_stderr(self, reference, plugin):
        self.assertEqual([result.stderr for result in plugin.results],
                         [result.stderr for result in reference.results])

    def assert_adds_only_notify_send_calls(self, w, steps, statuses, messages):
        """The plugin calls notify-send with `messages`; in everything else it equals the frozen CLI, which
        notifies nobody without osascript."""
        reference = w.execute(reference_launch(), [catch_up_twin(step) for step in steps])
        plugin = w.execute(plugin_launch(), steps)
        forget_store(reference)
        forget_store(plugin)
        self.assertEqual([result.status for result in reference.results], statuses)
        self.assertEqual(reference.notification_calls("notify-send"), [])
        calls = plugin.notification_calls("notify-send")
        plugin.tree = {path: entry for path, entry in plugin.tree.items()
                       if not path.startswith("capture/notify-send-")}
        self.assert_same_jobs(reference, plugin)
        self.assert_same_stderr(reference, plugin)
        self.assertEqual(calls, [["Weekly report", message] for message in messages],
                         "the plugin's notify-send calls")

    def test_osascript_through_path_with_the_same_text_and_failures_ignored(self):
        w = self.notifying_world("osascript")
        steps = [
            self.step(w, "success", "weekly"),
            self.step(w, "failure", "weekly", model_status=1),
            self.step(w, "silenced", "weekly", no_notify="1"),
            self.step(w, "zero does not silence", "weekly", no_notify="0"),
            self.step(w, "empty does not silence", "weekly", no_notify=""),
            self.step(w, "notification program fails", "weekly",
                      before=lambda: write_file(os.path.join(w.capture, "osascript.status"), "7")),
        ]

        def anchors(reference):
            self.assertEqual([reference.status(i) for i in range(6)], [0, 1, 0, 0, 0, 0])
            self.assert_osascript_calls(reference, [self.READY, self.FAILED, self.READY, self.READY, self.READY])

        self.compare_jobs(w, steps, anchors)

    def test_osascript_is_the_only_program_called_when_notify_send_is_on_path_too(self):
        w = self.notifying_world("osascript")
        early = os.path.join(w.run, "early")  # before osascript's directory: the program decides, not the directory
        w.install_fake_notifier("notify-send", early)
        steps = [
            self.step(w, "ready", "weekly", first=[early]),
            self.step(w, "failed", "weekly", model_status=1, first=[early]),
            self.step(w, "silenced", "weekly", no_notify="false", first=[early]),
            self.step(w, "osascript fails", "weekly", first=[early],
                      before=lambda: write_file(os.path.join(w.capture, "osascript.status"), "7")),
            self.step(w, "osascript cannot be started", "weekly", first=[early],
                      before=lambda: write_file(os.path.join(w.bin, "osascript"), UNSTARTABLE_PROGRAM, 0o755)),
        ]

        def anchors(reference):
            self.assertEqual([reference.status(i) for i in range(5)], [0, 1, 0, 0, 0])
            self.assert_osascript_calls(reference, [self.READY, self.FAILED, self.READY])
            self.assertEqual(reference.notification_calls("notify-send"), [])

        self.assert_same_stderr(*self.compare_jobs(w, steps, anchors))

    def test_notify_send_shows_the_same_messages_without_osascript(self):
        w = self.notifying_world("notify-send")
        steps = [
            self.step(w, "weekly fails", "weekly", model_status=1),
            self.step(w, "weekly is ready", "weekly"),
            self.step(w, "weekly has nothing to do", "weekly", keep=True),
            self.step(w, "report fails", "weekly", model_status=1),
            self.step(w, "report is ready", "weekly"),
        ]
        self.assert_adds_only_notify_send_calls(w, steps, [1, 0, 0, 1, 0],
                                                [self.FAILED, self.READY, self.FAILED, self.READY])

    def test_no_notify_silences_notify_send_unless_empty_or_zero(self):
        w = self.notifying_world("notify-send")
        # The silenced reports fail and the others succeed, so the messages tell which steps notified.
        steps = [
            self.step(w, "one silences", "weekly", model_status=1, no_notify="1"),
            self.step(w, "any other text silences", "weekly", model_status=1, no_notify="false"),
            self.step(w, "zero does not silence", "weekly", no_notify="0"),
            self.step(w, "empty does not silence", "weekly", no_notify=""),
        ]
        self.assert_adds_only_notify_send_calls(w, steps, [1, 1, 0, 0], [self.READY, self.READY])

    def test_a_notify_send_that_fails_or_cannot_be_started_is_ignored(self):
        w = self.notifying_world("notify-send")
        write_file(os.path.join(w.capture, "notify-send.status"), "7")
        steps = [
            self.step(w, "fails for a ready report", "weekly"),
            self.step(w, "fails for a failed report", "weekly", model_status=1),
            self.step(w, "cannot be started", "weekly",
                      before=lambda: write_file(os.path.join(w.bin, "notify-send"), UNSTARTABLE_PROGRAM, 0o755)),
        ]
        self.assert_adds_only_notify_send_calls(w, steps, [0, 1, 0], [self.READY, self.FAILED])

    def test_nothing_happens_when_neither_program_is_on_path(self):
        w = self.notifying_world()
        steps = [self.step(w, "failed", "weekly", model_status=1), self.step(w, "ready", "weekly")]

        def anchors(reference):
            self.assertEqual([reference.status(i) for i in range(2)], [1, 0])
            self.assertEqual(reference.model_calls(), 2)

        self.assert_same_stderr(*self.compare_jobs(w, steps, anchors))


class WeeklyFailure(AcceptanceCase):

    def test_weekly_survives_an_unexpected_failure(self):
        """An exception that is not a report error is logged and exits 1."""
        w = self.world(skill=False)
        os.makedirs(w.worklog, mode=0o700)
        write_file(os.path.join(w.worklog, "reports"), "a regular file where the reports directory belongs")
        plugin = w.execute(plugin_launch(), [Step("weekly", name="report cannot write")])
        self.assertEqual((plugin.status(), plugin.stdout()), (1, ""))
        self.assertTrue(any(" report failed: " in line for line in plugin.log()), plugin.log())


if __name__ == "__main__":
    unittest.main()
