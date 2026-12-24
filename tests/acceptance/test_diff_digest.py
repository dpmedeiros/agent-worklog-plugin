"""The digest of one whole week against the frozen CLI.

The frozen CLI sweeps the transcripts into records and prints `digest --week <Friday>`. The plugin reads the same
transcripts and prints `digest --from <Friday before>T17:00 --to <Friday>T17:00`. The two texts must be the same byte
for byte, and the sessions of `digest --json` must carry the frozen CLI's values.

A transcript older than every range is planted, so that no range needs the sentence about deleted transcripts.
"""

import datetime
import random

from wl_acc_catalog import F1, F2, F3, SEVERAL_WEEKS, all_cases, plant
from wl_acc_support import AcceptanceCase, Raw, SESSION_KEYS, Step, plugin_launch, reference_launch
from wl_acc_transcripts import commit_output

NOW = "2026-12-28T09:00:00"
EMPTY_FRIDAY = "2026-12-04"  # no case works in the week that closes then
TIME_ZONES = ("UTC", "America/New_York", "Asia/Kolkata", "Pacific/Auckland", "Pacific/Honolulu", "Europe/Berlin")


def week_before(friday):
    return (datetime.date.fromisoformat(friday) - datetime.timedelta(days=7)).isoformat()


def week_range(friday):
    return ("--from", f"{week_before(friday)}T17:00", "--to", f"{friday}T17:00")


def comparable(session):
    """The documented fields; the frozen CLI's session has more. Its times keep their milliseconds."""
    return {key: value for key, value in session.items() if key in SESSION_KEYS}


def plant_old_transcript(w, at="2026-09-01T10:00:00"):
    old = w.transcript(session="long-ago")
    old.user("Work of long ago", at)
    w.add_transcript("-work-old", "long-ago", old, at)


class DigestDifferential(AcceptanceCase):

    def compare_weeks(self, w, fridays, check, now=NOW):
        """`check(friday, {session id: session})` asserts facts about the frozen CLI's sessions of each week."""
        plant_old_transcript(w)
        shapes = [(friday, json) for friday in fridays for json in ((), ("--json",))]
        reference = w.execute(reference_launch(), [Step("sweep", "--all", now=now)] + [
            Step("digest", "--week", friday, *json, now=now) for friday, json in shapes])
        plugin = w.execute(plugin_launch(), [
            Step("digest", *week_range(friday), *json, now=now) for friday, json in shapes])
        for number, friday in enumerate(fridays):
            text, structured = 2 * number, 2 * number + 1
            for index in (0, text + 1, structured + 1):
                self.assert_ok(reference, index)
            expected = reference.json_out(structured + 1)["sessions"]
            check(friday, {session["session_id"]: session for session in expected})
            with self.subTest(week=friday, output="text"):
                self.assertEqual((plugin.status(text), plugin.stderr(text)), (0, ""))
                self.assertMultiLineEqual(plugin.stdout(text), reference.stdout(text + 1))
            with self.subTest(week=friday, output="json"):
                self.assertEqual((plugin.status(structured), plugin.stderr(structured)), (0, ""))
                sessions = plugin.json_out(structured)["sessions"]
                for session in sessions:
                    self.assertEqual(set(session), SESSION_KEYS)
                self.assertEqual([comparable(session) for session in sessions],
                                 [comparable(session) for session in expected])
        return plugin

    def test_every_kind_of_session_is_shown_or_left_out_as_the_frozen_cli_does(self):
        w = self.world()
        cases = all_cases(w)
        plant(w, cases)

        def check(friday, sessions):
            for case in cases:
                if friday not in case.weeks:
                    continue
                with self.subTest(anchor=case.name, week=friday):
                    expected = case.weeks[friday]
                    self.assertEqual(case.name in sessions, expected is not None)
                    for key, value in (expected or {}).items():
                        self.assertEqual(sessions[case.name][key], value, key)

        self.compare_weeks(w, (F1, F2, F3), check)

    def test_a_week_without_work_gives_the_frozen_text(self):
        w = self.world()
        plant(w, SEVERAL_WEEKS[:3])
        plugin = self.compare_weeks(w, (EMPTY_FRIDAY,), lambda friday, sessions: self.assertEqual(sessions, {}))
        self.assertIn("No work sessions were recorded in this window.", plugin.stdout(0))

    def test_the_friday_close_in_every_time_zone(self):
        """17:00:00.000 local still belongs to the closing week, one millisecond later to the next."""
        for tz in TIME_ZONES:
            with self.subTest(tz=tz):
                w = self.world(tz=tz)
                plant(w, SEVERAL_WEEKS[:1])

                def check(friday, sessions):
                    self.assertEqual(sessions["boundary-two-prompts"]["prompts"], {
                        F1: ["exactly at the opening"], F2: ["before the close", "exactly at the close"],
                        F3: ["after the close"]}[friday])

                self.compare_weeks(w, (F1, F2, F3), check)

    def test_a_week_with_a_clock_change_is_seven_days_of_wall_clock(self):
        """Its first line is the one of any other week, although it lasts 167 or 169 hours."""

        def us_spring(t):  # New York: clocks go forward on Sunday 2027-03-14
            t.user("at close est", "2027-03-12T17:00:00.000")
            t.user("after close est", "2027-03-12T17:00:00.001")
            t.user("at close edt", "2027-03-19T17:00:00.000")
            t.user("after close edt", "2027-03-19T17:00:00.001")

        def berlin_autumn(t):  # Berlin: clocks go back on Sunday 2026-10-25; Z stamps keep the double hour exact
            t.user("friday close cest", Raw("2026-10-23T15:00:00.000Z"))
            t.user("just after cest close", Raw("2026-10-23T15:00:00.001Z"))
            t.user("first 02:30 cest", Raw("2026-10-25T00:30:00.000Z"))
            t.user("second 02:30 cet", Raw("2026-10-25T01:30:00.000Z"))
            t.user("friday close cet", Raw("2026-10-30T16:00:00.000Z"))
            t.user("just after cet close", Raw("2026-10-30T16:00:00.001Z"))

        cases = (
            ("America/New_York", us_spring, "2027-03-19", "2027-03-22T10:00:00", ["after close est", "at close edt"]),
            ("Europe/Berlin", berlin_autumn, "2026-10-30", "2026-11-02T10:00:00",
             ["just after cest close", "first 02:30 cest", "second 02:30 cet", "friday close cet"]))
        for tz, build, friday, now, prompts in cases:
            with self.subTest(tz=tz):
                w = self.world(tz=tz)
                t = w.transcript(cwd=w.make_repo("alpha"), branch="main", session="clock-change")
                build(t)
                w.add_transcript("-work-alpha", "clock-change", t, now)
                self.compare_weeks(w, (friday,), lambda _friday, sessions: self.assertEqual(
                    sessions["clock-change"]["prompts"], prompts), now=now)

    def test_random_sessions_over_six_weeks(self):
        """Seeded sessions that mix every kind of entry, repositories, broken lines and report requests."""
        for seed in (1, 2, 3):
            with self.subTest(seed=seed):
                w = self.world()
                fridays = ["2026-11-20", "2026-11-27", "2026-12-04", F1, F2, F3]
                plant_random_sessions(w, random.Random(seed), "2026-11-13T17:00:00", 42, 24)
                shown = []
                self.compare_weeks(w, fridays, lambda _friday, sessions: shown.append(len(sessions)))
                self.assertGreaterEqual(min(shown), 2, "every week shows several sessions")
                self.assertEqual(len(shown), len(fridays))

    def test_an_entry_with_an_impossible_date_does_not_hide_the_rest_of_its_session(self):
        """No comparison: the frozen CLI counts such an entry with the one before it, and the
        plugin makes no promise about it."""
        w = self.world()
        plant_old_transcript(w)
        t = w.transcript(cwd=w.make_repo("alpha"), session="odd-dates")
        t.user("normal", "2026-12-17T10:00:00")
        t.tool_result(commit_output("main", "abc1234", "Normal commit"), "2026-12-17T10:01:00")
        t.user("far future", Raw("9999-12-31T23:59:59.999Z"))
        t.user("far past", Raw("0001-01-01T00:00:00+14:00"))
        t.tool_result(commit_output("main", "abc1235", "Commit after the odd dates"), "2026-12-17T10:30:00")
        w.add_transcript("-work-alpha", "odd-dates", t, "2026-12-20T10:00:00")
        plugin = w.execute(plugin_launch(), [Step("digest", *week_range(F2), "--json", now=NOW)])
        self.assert_ok(plugin)
        (session,) = plugin.json_out()["sessions"]
        self.assertEqual(session["commits"], ["Normal commit", "Commit after the odd dates"])
        self.assertEqual(session["prompts"][0], "normal")


def plant_random_sessions(w, rng, start, days, count):
    """`count` sessions of random entries, each starting inside the `days` after `start`."""
    first = datetime.datetime.fromisoformat(start)
    last = first + datetime.timedelta(days=days)
    for number in range(count):
        name = f"random-{number:02d}"
        project = rng.choice(["-work-alpha"] * 6 + ["-private-tmp-x", "-home-me--cache-y"])
        repo = w.make_repo(rng.choice(["alpha", "beta", "gamma"]))
        t = w.transcript(cwd=rng.choice([repo, w.make_plain_dir("plain"), "/gone/delta"]), branch="main", session=name)
        moment = first + datetime.timedelta(seconds=rng.randrange(days * 86400))
        longest = rng.choice([3600, 86400, 5 * 86400])
        entries = rng.randrange(3, 25)
        latest = first
        for _ in range(entries):
            if moment > last:
                break
            latest = moment
            random_entry(rng, t, number, moment.isoformat(timespec="milliseconds"))
            moment += datetime.timedelta(milliseconds=rng.randrange(1, longest * 1000))
        w.add_transcript(project, name, t, latest.isoformat(timespec="milliseconds"))


def random_entry(rng, t, number, at):
    text = f"PROJ-{rng.randrange(1, 40)} step {rng.randrange(1000)} @notes  spaced\nsecond line \u65e5"
    at = rng.choice([at] * 9 + [None])
    kinds = {
        "prompt": lambda: t.user("Do " + text, at, branch=rng.choice(["main", "topic"])),
        "blocks": lambda: t.user_text_block("Look at " + text, at),
        "reply": lambda: t.assistant("Done with " + text, at),
        "commit": lambda: t.tool_result(commit_output("main", "abc1234", f"Commit {rng.randrange(1000)}"), at),
        "edit": lambda: t.edit(f"/work/file-{rng.randrange(6)}.py", at),
        "goal": lambda: t.command("goal", f"Goal {rng.randrange(100)}", at),
        "mr": lambda: t.assistant(f"See https://git.example.test/g/p/-/merge_requests/{rng.randrange(9)}", at),
        "report": lambda: t.user("/weekly-report last", at),
        "tool": lambda: t.tool_use("Bash", {"command": "worklog digest --json"}, at),
        "agent": lambda: t.tool_use("Task", {"prompt": "x"}, at),
        "side": lambda: t.user("Sidechain " + text, at, isSidechain=True),
        "meta": lambda: t.user("Hidden " + text, at, isMeta=True),
        "noise": lambda: t.user("<system-reminder>noise</system-reminder>", at),
        "broken": lambda: t.raw('{"type": "user", "timestamp": "2026-12-1'),
        "list": lambda: t.raw(f"[{number}]"),
    }
    names = ["prompt"] * 5 + ["reply"] * 4 + ["commit"] * 3 + ["edit"] * 3 + sorted(kinds)
    kinds[rng.choice(names)]()


if __name__ == "__main__":
    import unittest
    unittest.main()
