"""`/worklog:skip`: a session in which it was typed stays out of everything written after that.

Only the log names a skipped session (its id and project folder), and `digest --json` gives the number of them.
"""

import json
import unittest

from wl_acc_diary import DiaryCase, SKIP_WRAPPER as WRAPPER, once, tokens_in

NAME, PROJECT, PROMPT = "hidden-session", "-work-hidden", "Prompt of the hidden session"
ARGUMENTS = "\n<command-args></command-args>"


def names_in(log):
    """The log lines that name the skipped session."""
    return [line for line in log.splitlines() if NAME in line]


class Skipping(DiaryCase):

    def two_sessions(self, d):
        """An open session and one that will be skipped, both with work in the week that closes on December 18."""
        self.shown = d.session("open").work("2026-12-15T10:00:00", "2026-12-20T10:00:00")
        hidden = d.session(NAME, repo="secret", project=PROJECT)
        hidden.prompt(PROMPT, "2026-12-15T11:00:00")
        self.hidden = hidden.work("2026-12-15T11:30:00", "2026-12-20T11:00:00")
        return hidden

    def assert_leaves_no_trace(self, d, *runs):
        """Neither the outputs nor any file but the log says anything about the skipped session."""
        written = d.everything_written().replace(d.log_text(), "")
        for text in [written] + [run.stdout + run.stderr + "".join(run.prompts) for run in runs]:
            for trace in (NAME, PROJECT, PROMPT, "secret", *self.hidden):
                self.assertNotIn(trace, text)
        for trace in (PROMPT, *self.hidden):
            self.assertNotIn(trace, d.log_text())

    def assert_logged_once(self, run):
        lines = names_in(run.log)
        self.assertEqual(len(lines), 1, run.log)
        self.assertIn(PROJECT, lines[0])

    def test_a_skipped_session_is_in_no_report_preview_or_range_and_only_the_log_names_it(self):
        d = self.diary("2026-12-11.md")
        self.two_sessions(d).skip("2026-12-20T12:00:00")
        week, later = self.shown
        now = "2026-12-21T09:00:00"
        scheduled = d.run("weekly", now=now)
        self.assertEqual((scheduled.written(), scheduled.tokens), (["2026-12-18.md"], once([week])))
        preview = d.run("report", now=now)
        self.assertEqual(preview.tokens, once([later]))
        ranged = d.run("report", "--from", "2026-12-12", now=now)
        self.assertEqual(ranged.tokens, once([week, later]))
        for run in (scheduled, preview, ranged):
            self.assert_logged_once(run)
        shown = d.run("digest", "--from", "2026-12-12", now=now)
        self.assertEqual(tokens_in(shown.stdout), once([week, later]))
        structured = d.run("digest", "--from", "2026-12-12", "--json", now=now)
        payload = json.loads(structured.stdout)
        self.assertEqual(payload["skipped_sessions"], 1)
        self.assertEqual([session["session_id"] for session in payload["sessions"]], ["open"])
        d.model(works=False)
        failed = d.run("report", now=now)
        self.assertEqual((failed.status, failed.written()), (1, ["2026-12-25.draft.digest.md"]))
        self.assert_leaves_no_trace(d, scheduled, preview, ranged, shown, structured, failed)

    def test_typed_after_a_failed_run_it_keeps_the_session_out_of_the_retry(self):
        """The command is stamped after the end of the span, and still the whole session stays out."""
        d = self.diary("2026-12-11.md")
        hidden = self.two_sessions(d)
        d.model(works=False)
        failed = d.run("weekly", now="2026-12-18T17:05:00")
        self.assertEqual(failed.tokens, once([self.shown[0], self.hidden[0]]), "not skipped yet")
        hidden.skip("2026-12-19T09:00:00")
        d.model(works=True)
        retry = d.run("weekly", now="2026-12-19T10:00:00")
        self.assertEqual((retry.status, retry.tokens), (0, once([self.shown[0]])))
        self.assert_logged_once(retry)

    def test_a_report_already_written_stays_and_a_resumed_session_stays_out_for_good(self):
        d = self.diary("2026-12-11.md")
        hidden = self.two_sessions(d)
        first = d.run("weekly", now="2026-12-18T17:05:00")
        self.assertIn(self.hidden[0], first.tokens)
        report = d.report("2026-12-18.md")
        hidden.skip("2026-12-20T12:00:00")
        hidden.work("2027-01-05T10:00:00", "2027-01-12T10:00:00")  # resumed weeks later, without typing it again
        other = d.session("other").work("2027-01-05T10:00:00", "2027-01-12T10:00:00")
        expected = {"2026-12-25T17:05:00": self.shown[1:], "2027-01-01T17:05:00": [], "2027-01-08T17:05:00": other[:1],
                    "2027-01-15T17:05:00": other[1:]}
        for now, tokens in expected.items():
            with self.subTest(now=now):
                run = d.run("weekly", now=now)
                self.assertEqual(run.written(), [now[:10] + ".md"])
                self.assertEqual(tokens_in("".join(run.prompts)), once(tokens))
                self.assertEqual(len(names_in(run.log)), 1 if tokens else 0, "one line when it has work in the span")
        self.assertEqual(d.report("2026-12-18.md"), report)

    def test_a_fork_is_skipped_when_it_copies_the_command_and_not_otherwise(self):
        d = self.diary("2026-12-11.md")
        base = d.session("base")
        copied = base.work("2026-12-14T10:00:00")
        before = d.session("fork-before", project="-work-beta")
        before.entries = list(base.entries)
        base.skip("2026-12-14T11:00:00")
        after = d.session("fork-after", project="-work-beta")
        after.entries = list(base.entries)
        kept = before.work("2026-12-16T10:00:00")
        after.work("2026-12-16T11:00:00")
        shown = json.loads(d.run("digest", "--json", now="2026-12-18T10:00:00").stdout)
        self.assertEqual([session["session_id"] for session in shown["sessions"]], ["fork-before"])
        self.assertEqual(shown["sessions"][0]["commits"], copied + kept)
        self.assertEqual(shown.get("skipped_sessions"), 2)
        run = d.run("weekly", now="2026-12-18T17:05:00")
        self.assertEqual(run.tokens, once(copied + kept))
        self.assertEqual([name for name in ("base", "fork-after", "fork-before") if name in run.log],
                         ["base", "fork-after"])

    def test_a_fork_made_after_compact_reports_its_new_work_only_until_the_command_is_typed_there(self):
        """Its transcript begins with the compact entries, so it holds the summary of the skipped conversation, but
        not the command."""
        d = self.diary("2026-12-11.md")
        base = d.session(NAME, repo="secret", project=PROJECT)
        base.prompt(PROMPT, "2026-12-15T10:00:00")
        self.hidden = base.work("2026-12-15T10:30:00")
        base.skip("2026-12-15T11:00:00")
        before = len(base.entries)
        base.compact(f"{PROMPT}: {self.hidden[0]} is done, for HID-77, see https://git.example.test/s/s/-/pull/9.",
                     "2026-12-15T12:00:00")
        fork = d.session("fork")
        fork.entries = base.entries[before:]
        fork.prompt("Work in the fork", "2026-12-20T10:00:00")
        new = fork.work("2026-12-20T10:30:00")

        now, options = "2026-12-21T09:00:00", ("digest", "--json", "--from", "2026-12-12")
        inherited = d.run(*options, "--to", "2026-12-18", now=now)
        self.assertEqual(json.loads(inherited.stdout)["sessions"], [], "a span with inherited entries only")
        shown = d.run(*options, now=now)
        payload = json.loads(shown.stdout)
        self.assertEqual(payload["skipped_sessions"], 1)
        (session,) = payload["sessions"]
        self.assertEqual((session["session_id"], session["prompts"], session["commits"]),
                         ("fork", ["Work in the fork"], new))
        self.assertEqual((session["goal"], session["jira_keys"], session["mr_urls"]), (None, [], []))
        report = d.run("report", now=now)
        self.assertEqual(report.tokens, once(new))
        self.assert_leaves_no_trace(d, inherited, shown, report)

        fork.skip("2026-12-21T10:00:00")
        payload = json.loads(d.run(*options, now="2026-12-21T11:00:00").stdout)
        self.assertEqual((payload["skipped_sessions"], payload["sessions"]), (2, []))

    def test_a_span_with_nothing_but_skipped_work_has_no_work(self):
        d = self.diary("2026-12-11.md")
        hidden = d.session(NAME, project=PROJECT)
        hidden.work("2026-12-15T10:00:00")
        hidden.skip("2026-12-15T11:00:00")
        run = d.run("weekly", now="2026-12-18T17:05:00")
        self.assertEqual((run.status, run.prompts, run.written()), (0, [], ["2026-12-18.md"]))
        self.assertIn("No work sessions", d.report("2026-12-18.md"))
        self.assert_logged_once(run)

    def test_a_skipped_session_outside_the_span_or_in_a_scratch_project_is_neither_counted_nor_logged(self):
        d = self.diary("2026-12-11.md", "2026-12-18.md")
        self.two_sessions(d).skip("2026-12-20T12:00:00")
        scratch = d.session(NAME + "-scratch", project="-private-tmp-x")
        scratch.work("2026-12-16T10:00:00")
        scratch.skip("2026-12-16T11:00:00")
        early, now = ("--from", "2026-12-16", "--to", "2026-12-17"), "2026-12-21T09:00:00"
        shown = d.run("digest", "--json", *early, now=now)
        self.assertEqual(shown.status, 0, shown.stderr)
        self.assertEqual(json.loads(shown.stdout)["skipped_sessions"], 0)
        run = d.run("report", *early, now=now)
        self.assertEqual((run.status, names_in(run.log)), (0, []))


class CommandForms(DiaryCase):
    """Which entries are the command. Every form is typed in a session of its own, all in one digest."""

    AT = "2026-12-15T12:00:00"

    def check(self, forms, skipped):
        d = self.diary("2026-12-11.md")
        for name, add in forms.items():
            session = d.session(name)
            session.work("2026-12-15T10:00:00")
            add(session)
        run = d.run("digest", "--json", now="2026-12-18T10:00:00")
        self.assertEqual(run.status, 0, run.stderr)
        payload = json.loads(run.stdout)
        shown = {session["session_id"] for session in payload["sessions"]}
        for name in forms:
            with self.subTest(form=name):
                self.assertEqual(name not in shown, skipped)
        self.assertEqual(payload.get("skipped_sessions"), len(forms) if skipped else 0)

    def typed(self, text, method="user", **extra):
        return lambda session: session.add(method, text, self.AT, **extra)

    def test_the_command_wrapper_at_the_start_of_a_user_text_skips(self):
        self.check({
            "as-observed": lambda session: session.skip(self.AT),
            "message-first": self.typed(WRAPPER + ARGUMENTS),
            "name-first": self.typed("<command-name>/worklog:skip</command-name>\n"
                                     "<command-message>worklog:skip</command-message>" + ARGUMENTS),
            "without-slash": self.typed("<command-name>worklog:skip</command-name>"),
            "with-arguments": self.typed(WRAPPER + "\n<command-args>please, for good</command-args>"),
            "whitespace-around": self.typed("\n  " + WRAPPER + "  \n"),
            "text-block": self.typed(WRAPPER, "user_text_block"),
            "later-block": self.typed([{"type": "text", "text": "Look at this"}, {"type": "text", "text": WRAPPER}],
                                      "user_blocks"),
            "flag-meta": self.typed(WRAPPER, isMeta=True),
            "flag-compact": self.typed(WRAPPER, isCompactSummary=True),
            "flag-transcript": self.typed(WRAPPER, isVisibleInTranscriptOnly=True),
        }, skipped=True)

    def test_quoted_commands_other_commands_and_other_speakers_do_not_skip(self):
        other = "<command-message>explain</command-message>\n<command-name>/explain</command-name>\n"
        self.check({
            "quoted-later": self.typed("What does this do?\n" + WRAPPER),
            "after-a-reminder": self.typed("<system-reminder>note</system-reminder>\n" + WRAPPER),
            "in-arguments": self.typed(other + f"<command-args>{WRAPPER}</command-args>"),
            "in-arguments-before-the-name": self.typed(
                "<command-message>explain</command-message>\n"
                "<command-args><command-name>/worklog:skip</command-name></command-args>\n"
                "<command-name>/explain</command-name>"),
            "after-another-command": self.typed(other + "<command-args></command-args>\n" + WRAPPER),
            "after-free-text": self.typed("<command-message>explain</command-message>\nwhat this means:\n"
                                          "<command-name>/worklog:skip</command-name>"),
            "message-of-another": self.typed("<command-message>worklog:skip</command-message>\n"
                                             "<command-name>/clear</command-name>"),
            "assistant": self.typed(WRAPPER, "assistant"),
            "tool-result": self.typed(WRAPPER, "tool_result"),
            "sidechain": self.typed(WRAPPER, isSidechain=True),
            "plain-text": self.typed("/worklog:skip"),
            "plain-text-short": self.typed("/skip"),  # what headless Claude Code writes for it
            "short-name-of-another": self.typed("<command-message>skip</command-message>\n"
                                                "<command-name>/skip</command-name>"),
            "longer-name": self.typed("<command-name>/worklog:skipper</command-name>"),
            "other-plugin": self.typed("<command-name>/other:skip</command-name>"),
            "other-command": self.typed("<command-name>/worklog:setup</command-name>"),
        }, skipped=False)


if __name__ == "__main__":
    unittest.main()
