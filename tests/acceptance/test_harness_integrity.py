"""The harness itself: what it compares, what it ignores, and that it can tell two different programs apart.

A differential suite is only as good as its comparator. These tests use no plugin code: they run the frozen
reference and deliberately altered wrappers around it, and check that the comparator (`find_differences`) notices
every kind of change and stays silent about the one thing it normalises (`recorded_at`).
"""

import os
import shutil
import stat
import sys
import unittest

from wl_acc_support import (AcceptanceCase, DEFAULT_REFERENCE, Entry, FROZEN_SHA256, Launch, Step, FRIDAYS,
                            find_differences, normalise, reference_cli, reference_launch, sha256_of,
                            snapshot, tree_differences)
from wl_acc_diary import Diary, once, tokens_in
from wl_acc_transcripts import commit_output

# A wrapper that runs the reference program, then alters one thing. argv: mutation, reference path, program args.
WRAPPER = r'''
import json, os, subprocess, sys
mutation, cli, args = sys.argv[1], sys.argv[2], sys.argv[3:]
data = sys.stdin.buffer.read()
done = subprocess.run([sys.executable, cli] + args, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
home = os.environ["WORKLOG_HOME"]
out, err, status = done.stdout, done.stderr, done.returncode


def records():
    found = []
    for current, _dirs, names in os.walk(os.path.join(home, "sessions")):
        found += [os.path.join(current, n) for n in sorted(names) if n.endswith(".json")]
    return sorted(found)


if mutation == "stdout":
    out += b"an extra line\n"
elif mutation == "status":
    status = 1 if status == 0 else 0
elif mutation == "stray":
    with open(os.path.join(home, "stray.txt"), "w") as stream:
        stream.write("x")
elif mutation == "record":
    for path in records():
        with open(path) as stream:
            record = json.load(stream)
        record["goal"] = "mutated"
        with open(path, "w") as stream:
            stream.write(json.dumps(record, indent=2) + "\n")
elif mutation == "mode":
    for path in records():
        os.chmod(path, 0o644)
elif mutation == "recorded_at":
    for path in records():
        with open(path) as stream:
            record = json.load(stream)
        record["recorded_at"] = "1999-01-01T00:00:00+00:00"
        with open(path, "w") as stream:
            stream.write(json.dumps(record, indent=2) + "\n")
elif mutation == "transient":
    marker = os.path.join(home, "reports", "9999-12-31.md")
    if args and args[0] == "digest":
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with open(marker, "w") as stream:
            stream.write("x")
    elif os.path.exists(marker):
        os.remove(marker)
sys.stdout.buffer.write(out)
sys.stderr.buffer.write(err)
sys.exit(status)
'''


def wrapper_launch(mutation):
    return Launch("wrapped-" + mutation, [sys.executable, "-c", WRAPPER, mutation, reference_cli()])


class ReferenceProgram(unittest.TestCase):

    def test_the_reference_is_the_frozen_program_and_executable(self):
        self.assertEqual(sha256_of(DEFAULT_REFERENCE), FROZEN_SHA256)
        self.assertEqual(sha256_of(reference_cli()), FROZEN_SHA256)
        status = os.lstat(DEFAULT_REFERENCE)
        self.assertTrue(stat.S_ISREG(status.st_mode), "a regular file, not a link to something that can change")
        self.assertEqual(stat.S_IMODE(status.st_mode), 0o755)


class Normalisation(unittest.TestCase):

    def test_only_recorded_at_is_normalised(self):
        text = ('{\n  "recorded_at": "2026-12-21T09:00:00+00:00",\n  "start": "2026-12-10T22:00:00-06:00",\n'
                '  "end": "2026-12-10T22:10:00-06:00",\n  "mtime": 1781234567.25\n}\n')
        changed = normalise(text, canonical_json=False)
        self.assertEqual(changed, text.replace("2026-12-21T09:00:00+00:00", "<recorded_at>"))
        self.assertEqual(normalise("no recorded stamp here\n", canonical_json=False), "no recorded stamp here\n")
        compact = '{"recorded_at":"x","start":"s"}'
        self.assertEqual(normalise(compact, canonical_json=False), '{"recorded_at":"<recorded_at>","start":"s"}')

    def test_key_order_counts_unless_the_comparison_is_told_to_ignore_it(self):
        first, second = '{"b": 1, "a": 2}\n', '{"a": 2, "b": 1}\n'
        self.assertNotEqual(normalise(first, canonical_json=False), normalise(second, canonical_json=False))
        self.assertEqual(normalise(first, canonical_json=True), normalise(second, canonical_json=True))
        self.assertEqual(normalise("not json\n", canonical_json=True), "not json\n")

    def test_the_tree_comparison_sees_file_set_kind_mode_and_content(self):
        base = {"a": Entry("file", 0o600, "one\n"), "d": Entry("dir", 0o700, ""), "l": Entry("link", 0o777, "a")}
        self.assertEqual(tree_differences(base, dict(base)), [])
        cases = {
            "missing": {key: value for key, value in base.items() if key != "a"},
            "extra": dict(base, extra=Entry("file", 0o600, "")),
            "mode": dict(base, a=Entry("file", 0o644, "one\n")),
            "content": dict(base, a=Entry("file", 0o600, "two\n")),
            "kind": dict(base, a=Entry("link", 0o600, "one\n")),
            "link target": dict(base, l=Entry("link", 0o777, "elsewhere")),
            "dir mode": dict(base, d=Entry("dir", 0o755, "")),
        }
        for name, other in cases.items():
            with self.subTest(change=name):
                self.assertNotEqual(tree_differences(base, other), [])

    def test_a_snapshot_records_modes_links_and_contents(self):
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            os.mkdir(os.path.join(root, "d"), 0o700)
            with open(os.path.join(root, "d", "f"), "w") as stream:
                stream.write('{"recorded_at": "now"}')
            os.chmod(os.path.join(root, "d", "f"), 0o640)
            os.symlink("d/f", os.path.join(root, "link"))
            tree = snapshot(root)
        self.assertEqual(sorted(tree), ["d", "d/f", "link"])
        self.assertEqual((tree["d"].kind, tree["d"].mode), ("dir", 0o700))
        self.assertEqual((tree["d/f"].kind, tree["d/f"].mode), ("file", 0o640))
        self.assertEqual(tree["d/f"].content, '{"recorded_at": "<recorded_at>"}')
        self.assertEqual((tree["link"].kind, tree["link"].content), ("link", "d/f"))


class Comparator(AcceptanceCase):
    """Run the reference and wrappers around it on one world; the comparator must tell them apart."""

    STEPS = None

    def build(self):
        w = self.world()
        t = w.transcript(cwd=w.make_repo("alpha"), branch="main", session="integrity-1")
        t.user("Build the export", "2026-12-17T10:00:00")
        t.edit("/work/alpha/a.py", "2026-12-17T10:10:00")
        t.tool_result(commit_output("main", "abc1234", "Add the export"), "2026-12-17T10:30:00")
        w.add_transcript("-work-alpha", "integrity-1", t, "2026-12-20T10:00:00")
        steps = [
            Step("sweep"),
            Step("digest", "--week", "last", "--json"),
            Step("window", "--week", "last"),
        ]
        return w, steps

    def test_the_reference_run_twice_gives_no_differences(self):
        w, steps = self.build()
        first = w.execute(reference_launch(), steps)
        second = w.execute(reference_launch(), steps)
        self.assertEqual(first.record_paths(), ["worklog/sessions/2026/12/2026-12-17-integrity-1.json"])
        self.assertEqual(find_differences(first, second), [])
        self.assertEqual(first.json_out(1)["window"]["friday"], FRIDAYS["last"])
        self.assertEqual(len(first.json_out(1)["sessions"]), 1)

    def test_every_kind_of_change_is_noticed(self):
        w, steps = self.build()
        reference = w.execute(reference_launch(), steps)
        expected = {
            "stdout": "stdout differs",
            "status": "exit status",
            "stray": "final tree",
            "record": "final tree",
            "mode": "final tree",
            "transient": "state right after the step differs",
        }
        for mutation, wording in expected.items():
            with self.subTest(mutation=mutation):
                candidate = w.execute(wrapper_launch(mutation), steps)
                found = find_differences(reference, candidate)
                self.assertNotEqual(found, [], f"the comparator missed a '{mutation}' change")
                shown = [label + ": " + message[:60] for label, message in found]
                self.assertTrue(any(wording in message or wording in label for label, message in found),
                                f"expected '{wording}' among {shown}")

    def test_a_changed_recorded_at_is_the_one_change_that_is_not_a_difference(self):
        w, steps = self.build()
        reference = w.execute(reference_launch(), steps)
        candidate = w.execute(wrapper_launch("recorded_at"), steps)
        with open(os.path.join(w.worklog, "sessions", "2026", "12", "2026-12-17-integrity-1.json")) as stream:
            self.assertIn("1999-01-01", stream.read(), "the wrapper really changed the stamp on disk")
        self.assertEqual(find_differences(reference, candidate), [])
        self.assertIn('"recorded_at": "<recorded_at>"',
                      candidate.text("worklog/sessions/2026/12/2026-12-17-integrity-1.json"))

    def test_an_unchanged_wrapper_agrees_with_the_reference(self):
        w, steps = self.build()
        reference = w.execute(reference_launch(), steps)
        candidate = w.execute(wrapper_launch("none"), steps)
        self.assertEqual(find_differences(reference, candidate), [])

    def test_compare_refuses_to_run_without_anchors_and_reports_a_failing_anchor(self):
        w, steps = self.build()
        with self.assertRaises(TypeError):
            self.compare(w, steps, None)
        with self.assertRaises(AssertionError):
            self.compare(w, steps, lambda outcome: self.assertEqual(len(outcome.record_paths()), 2))
        reference, candidate = self.compare(w, steps, lambda outcome: self.assertEqual(len(outcome.record_paths()), 1),
                                            plugin=reference_launch())
        self.assertEqual(find_differences(reference, candidate), [])

    def test_the_environment_of_a_program_is_built_from_scratch(self):
        w = self.world()
        os.environ["WORKLOG_ACC_PROBE"] = "leaks"
        self.addCleanup(os.environ.pop, "WORKLOG_ACC_PROBE", None)
        env = w.environment(Step("window"), reference_launch())
        self.assertEqual(sorted(env), ["CLAUDE_HOME", "HOME", "PATH", "PYTHONDONTWRITEBYTECODE", "TZ",
                                       "WORKLOG_CLAUDE_BIN", "WORKLOG_HOME", "WORKLOG_NOW", "WORKLOG_NO_NOTIFY"])
        self.assertNotIn("WORKLOG_ACC_PROBE", env)
        self.assertEqual(env["PATH"].split(os.pathsep)[-2:], ["/usr/bin", "/bin"])
        without_now = w.environment(Step("window", now=None), reference_launch())
        self.assertNotIn("WORKLOG_NOW", without_now)
        removed = w.environment(Step("window", env={"TZ": None, "HOME": w.run}), reference_launch())
        self.assertNotIn("TZ", removed)
        self.assertEqual(removed["HOME"], w.run)

    def test_enabled_notifications_are_refused_when_path_leaves_the_world(self):
        w = self.world()
        for value in (None, "", "0"):
            with self.subTest(no_notify=value):
                with self.assertRaisesRegex(RuntimeError, "notifications are enabled"):
                    w.environment(Step("report", env={"WORKLOG_NO_NOTIFY": value}), reference_launch())
                path = w.environment(Step("report", env=w.notify_env(value)), reference_launch())["PATH"]
                for program in ("osascript", "notify-send"):
                    self.assertIsNone(shutil.which(program, path=path))

    def test_the_world_is_restored_before_every_run(self):
        w, steps = self.build()
        first = w.execute(reference_launch(), steps)
        self.assertTrue(first.exists("worklog/sessions"))
        second = w.execute(reference_launch(), [Step("window", "--week", "last")])
        self.assertFalse(second.exists("worklog/sessions"), "the records of the earlier run must be gone")
        self.assertEqual(second.model_calls(), 0)


# A stand-in for the scheduled job: the frozen `report --catch-up`, which is right for weeks without a failure. With
# `touch` it also changes a transcript, with `repeat` it sends every digest line twice.
STAND_IN = r'''
import os, subprocess, sys
mutation, cli = sys.argv[1], sys.argv[2]
status = subprocess.run([sys.executable, cli, "report", "--catch-up"]).returncode
projects = os.path.join(os.environ["CLAUDE_HOME"], "projects")
if mutation == "touch":
    for current, _dirs, names in os.walk(projects):
        for name in names:
            os.utime(os.path.join(current, name))
elif mutation == "repeat":
    capture = os.path.join(os.path.dirname(os.environ["WORKLOG_HOME"]), "capture")
    for name in os.listdir(capture):
        if name.endswith(".stdin"):
            with open(os.path.join(capture, name), "r+") as stream:
                text = stream.read()
                stream.write(text[text.index("# Digest"):])
sys.exit(status)
'''


class DiaryHelpers(AcceptanceCase):
    """The diary of wl_acc_diary.py tells a job that reports every entry once from jobs that do not."""

    def three_weeks(self, mutation, fails=()):
        d = Diary(self.world(), Launch(mutation, [sys.executable, "-c", STAND_IN, mutation, reference_cli()]))
        d.session("s").work("2026-12-11T16:00:00", "2026-12-11T17:00:01", "2026-12-18T17:00:00", None,
                            "2026-12-18T17:03:00", "2026-12-24T10:00:00")
        reported = {}
        for now in ("2026-12-11T17:05:00", "2026-12-18T17:05:00", "2026-12-25T17:05:00"):
            d.model(works=now not in fails)
            run = d.run("weekly", now=now)
            if run.status == 0:
                for token, count in run.tokens.items():
                    reported[token] = reported.get(token, 0) + count
        return d, reported

    def test_a_steady_job_reports_every_entry_once(self):
        d, reported = self.three_weeks("none")
        self.assertEqual(reported, once(d.work))
        self.assertEqual(len(d.work), 6)
        self.assertTrue(d.trespasses, "the frozen CLI writes records, which the diary notes")
        self.assertFalse([note for note in d.trespasses if "transcript" in note.split("store")[0]])

    def test_a_job_that_forgets_a_failed_week_is_noticed(self):
        d, reported = self.three_weeks("none", fails=("2026-12-18T17:05:00",))
        self.assertEqual(sorted(set(d.work) - set(reported)), ["T0002", "T0003", "T0004"])

    def test_a_job_that_repeats_work_or_touches_a_transcript_is_noticed(self):
        d, reported = self.three_weeks("repeat")
        self.assertEqual(set(reported.values()), {2})
        d, _reported = self.three_weeks("touch")
        self.assertTrue([note for note in d.trespasses if note.endswith("changed a transcript")])

    def test_the_transcripts_grow_with_the_clock(self):
        d = Diary(self.world())
        session = d.session("s")
        first = session.work("2026-12-11T10:00:00")
        second = session.work("2026-12-12T10:00:00", None)
        path = os.path.join(d.w.projects, "-work-alpha", "s.jsonl")
        for now, present, changed in (("2026-12-11T12:00:00", first, "2026-12-11T10:00:00"),
                                      ("2026-12-13T12:00:00", first + second, "2026-12-12T10:00:00")):
            d.write_transcripts(now)
            with open(path) as stream:
                self.assertEqual(tokens_in(stream.read()), once(present))
            self.assertEqual(os.stat(path).st_mtime, d.w.epoch(changed))


if __name__ == "__main__":
    unittest.main()
