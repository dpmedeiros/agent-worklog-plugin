"""The headless model runner.

The adapter says how to start the model (`model_run`) and how to clean the prompt (`neutralize`). The core runs it:
the child's stdin carries `neutralize(prompt)`, its environment has `WORKLOG_SKIP=1`, it runs in `WORKLOG_HOME`, and
a non-zero exit becomes a failure `model exited with status N: <reason>` whose reason is the last non-empty line of
stderr, else of stdout, cut to 200 characters. The core keeps that capture for every harness.

The core is exercised with a harness double, so the runner is tested apart from Claude. The Claude adapter's own
`model_run` is tested at the end. No test starts a real model: every child is a fake program.
"""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract_kit as kit  # noqa: E402

BULLETS = "- Delivered the planned outcomes\n"
LONG_LINE = "".join("%03d-" % number for number in range(1, 100))  # every position distinct: a wrong cut shows
WIDE_LINE = kit.E_ACUTE * 250
REASON_LIMIT = 200
NO_TEXT_MESSAGE = "there is no report text"
NO_BULLET_MESSAGE = "the text has no Markdown bullet line, so it is not a report"


def expected_message(status, reason):
    """The message of a failed run. With no reason it ends at the colon (the code leaves a space, so compare rstripped)."""
    return ("model exited with status %d: %s" % (status, reason)).rstrip()


class FakeHarness:
    """A harness double with only what the runner may use: `model_run` and `neutralize`."""

    name = "fake"

    def __init__(self, case, argv, timeout=60, neutralizer=None):
        self._case = case
        self._argv = list(argv)
        self._timeout = timeout
        self._neutralizer = neutralizer or (lambda text: text)

    def model_run(self):
        return self._case.core_attr("ModelRun")(argv=list(self._argv), timeout_seconds=self._timeout)

    def neutralize(self, text):
        return self._neutralizer(text)

    def __getattr__(self, name):
        raise AssertionError("the model runner used harness.%s, which is outside the runner interface" % name)


class ModelRunnerTest(kit.ContractCase):
    def program(self, name="fake-model", **options):
        return kit.FakeProgram(self.bin_dir, name, **options)

    def harness_for(self, program, *extra, **options):
        return FakeHarness(self, [program.path] + list(extra), **options)

    def failure_of(self, program, prompt="Digest of the week"):
        error_type = self.core_attr(kit.REPORT_ERROR)
        with self.assertRaises(error_type) as caught:
            self.run_model(self.harness_for(program), prompt)
        return str(caught.exception).rstrip()

    def only_call(self, program):
        calls = program.calls()
        self.assertEqual(len(calls), 1, "expected exactly one call of the model, got %d" % len(calls))
        return calls[0]

    # ---- what the child is given -----------------------------------------------------------------------------------

    def test_the_child_gets_the_harness_argv_as_it_is_and_the_prompt_on_stdin(self):
        program = self.program(stdout=BULLETS)

        result = self.run_model(self.harness_for(program, "--flag-one", "value two", ""), "Digest line one\nline two")

        call = self.only_call(program)
        self.assertEqual(call["argv"], ["--flag-one", "value two", ""])
        self.assertEqual(call["stdin"], "Digest line one\nline two")
        self.assertEqual(result, BULLETS.strip())

    def test_the_prompt_goes_through_the_harness_neutralizer_before_it_reaches_the_child(self):
        program = self.program(stdout=BULLETS)
        harness = self.harness_for(program, neutralizer=lambda text: "<<" + text.upper() + ">>")

        self.run_model(harness, "Digest of the week")

        self.assertEqual(self.only_call(program)["stdin"], "<<DIGEST OF THE WEEK>>")

    def test_a_prompt_with_characters_beyond_ascii_reaches_the_child_as_utf_8(self):
        program = self.program(stdout=BULLETS)
        prompt = "r%ssum%s %s %s" % (kit.E_ACUTE, kit.E_ACUTE, kit.CJK_TEXT, kit.EMOJI)

        self.run_model(self.harness_for(program), prompt)

        self.assertEqual(self.only_call(program)["stdin"], prompt)

    def test_the_child_environment_has_worklog_skip_set_to_1_and_keeps_the_rest(self):
        for index, value in enumerate((None, "0", "1")):
            with self.subTest(inherited_worklog_skip=value):
                self.use_env(WORKLOG_SKIP=value, WORKLOG_P1_MARK="kept")
                program = self.program(name="env-model-%d" % index, stdout=BULLETS)

                self.run_model(self.harness_for(program), "Digest")

                call = self.only_call(program)
                self.assertEqual(call["skip"], "1")
                self.assertEqual(call["mark"], "kept")

    def test_the_child_runs_in_the_data_directory(self):
        program = self.program(stdout=BULLETS)

        self.run_model(self.harness_for(program), "Digest")

        self.assertEqual(os.path.realpath(self.only_call(program)["cwd"]), os.path.realpath(self.worklog_home))

    def test_the_data_directory_is_created_when_it_does_not_exist_yet(self):
        fresh = os.path.join(self.root, "fresh", "worklog")
        self.use_env(WORKLOG_HOME=fresh)
        program = self.program(stdout=BULLETS)

        self.run_model(self.harness_for(program), "Digest")

        self.assertEqual(os.path.realpath(self.only_call(program)["cwd"]), os.path.realpath(fresh))

    def test_the_binary_is_run_directly_so_spaces_and_shell_characters_in_its_path_are_harmless(self):
        directory = self.make_dir("dir with $spaces; and (parens)")
        program = kit.FakeProgram(directory, "fake model", stdout=BULLETS)

        result = self.run_model(self.harness_for(program, "--flag; echo hacked"), "Digest")

        self.assertEqual(result, BULLETS.strip())
        self.assertEqual(self.only_call(program)["argv"], ["--flag; echo hacked"])

    # ---- what comes back -------------------------------------------------------------------------------------------

    def test_the_output_is_stripped_of_surrounding_whitespace(self):
        program = self.program(stdout="\n\n- one\n- two  \n\n")

        self.assertEqual(self.run_model(self.harness_for(program), "Digest"), "- one\n- two")

    def test_a_zero_exit_with_a_bullet_is_a_report_whatever_stderr_says(self):
        program = self.program(stdout=BULLETS, stderr="warning: slow response\n")

        self.assertEqual(self.run_model(self.harness_for(program), "Digest"), BULLETS.strip())

    def test_the_models_own_at_signs_come_back_untouched(self):
        returned = "\n- Updated @notes.md for alice@example.test\n\n"
        program = self.program(stdout=returned)
        harness = self.harness_for(program, neutralizer=lambda text: text.replace("@", "#"))

        result = self.run_model(harness, "Review @notes.md")

        self.assertEqual(self.only_call(program)["stdin"], "Review #notes.md")
        self.assertEqual(result, returned.strip())

    def test_a_zero_exit_without_text_keeps_its_own_message_even_when_stderr_has_text(self):
        program = self.program(stdout="  \n\n", stderr="warning: nothing to say\n")

        self.assertEqual(self.failure_of(program), NO_TEXT_MESSAGE)

    def test_a_zero_exit_with_prose_only_keeps_its_own_message(self):
        program = self.program(stdout="I could not summarize this week.\nSecond line\n", stderr="warning: slow\n")

        self.assertEqual(self.failure_of(program), NO_BULLET_MESSAGE)

    # ---- the failure reason ----------------------------------------------------------------------------------------

    def test_a_non_zero_exit_names_the_status_and_the_last_non_empty_line_of_the_right_stream(self):
        cases = (
            ("stderr only", "", "warning: retrying the request\nerror: invalid API key\n", 1, "error: invalid API key"),
            ("stdout only", "starting the session\nspend limit reached\n", "", 1, "spend limit reached"),
            ("stderr wins over stdout", "stdout notice\nstdout last\n", "stderr notice\nstderr last\n", 1,
             "stderr last"),
            ("nothing printed", "", "", 2, ""),
            ("blank lines after the stderr text", "", "first problem\nthe real reason\n\n\n\n", 1, "the real reason"),
            ("blank lines after the stdout text", "usage notice\nspend limit reached\n\n\n", "", 1,
             "spend limit reached"),
            ("space-only lines after the stderr text", "", "the real reason\n   \n\t\n", 1, "the real reason"),
            ("space-only lines after the stdout text", "spend limit reached\n   \n\t\n", "", 1, "spend limit reached"),
            ("space-only stderr falls back to stdout", "spend limit reached\n", "   \n\t\n", 1, "spend limit reached"),
            ("blank stderr falls back to stdout", "usage notice\nspend limit reached\n\n", "\n\n\n", 1,
             "spend limit reached"),
            ("bullet output does not make it a success", "- Consolidated the policy\n- partial outcome\n", "", 3,
             "- partial outcome"),
        )
        for index, (label, stdout, stderr, status, reason) in enumerate(cases):
            with self.subTest(case=label):
                program = self.program(name="failing-%d" % index, stdout=stdout, stderr=stderr, exit_code=status)

                self.assertEqual(self.failure_of(program), expected_message(status, reason))

    def test_a_reason_is_cut_to_200_characters_from_either_stream(self):
        for length in (1, 199, 200, 201, 396):
            for stream in ("stderr", "stdout"):
                with self.subTest(length=length, stream=stream):
                    line = LONG_LINE[:length] + "\n"
                    options = {stream: "short first line\n" + line + "\n"}
                    program = self.program(name="cut-%s-%d" % (stream, length), exit_code=1, **options)

                    expected = expected_message(1, LONG_LINE[:min(length, REASON_LIMIT)])
                    self.assertEqual(self.failure_of(program), expected)

    def test_the_cut_counts_characters_and_not_bytes(self):
        program = self.program(stdout=WIDE_LINE + "\n", exit_code=1)

        self.assertEqual(self.failure_of(program), expected_message(1, WIDE_LINE[:REASON_LIMIT]))

    # ---- a child that cannot be started or does not finish ----------------------------------------------------------

    def test_a_binary_that_cannot_be_started_is_a_report_error(self):
        error_type = self.core_attr(kit.REPORT_ERROR)
        harness = FakeHarness(self, [os.path.join(self.root, "no-such-binary")])

        with self.assertRaises(error_type):
            self.run_model(harness, "Digest")

    def test_the_timeout_comes_from_the_harness_and_a_child_that_overruns_it_is_a_report_error(self):
        error_type = self.core_attr(kit.REPORT_ERROR)
        program = self.program(name="slow-model", sleep=30, stdout=BULLETS)
        started = time.monotonic()

        with self.assertRaises(error_type):
            self.run_model(self.harness_for(program, timeout=1), "Digest")

        self.assertLess(time.monotonic() - started, 20, "the run was not cut off by the harness's timeout")


class ClaudeModelRunTest(kit.ContractCase):
    """The Claude adapter's side: the resolved binary, the flags and the 900 second limit."""

    def test_the_run_is_the_binary_named_by_the_environment_then_the_fixed_flags_with_a_900_second_limit(self):
        binary = os.path.join(self.root, "models", "headless-model")
        self.use_env(WORKLOG_CLAUDE_BIN=binary)

        run = self.claude().model_run()

        self.assertIsInstance(run, self.core_attr("ModelRun"))
        self.assertEqual(run.argv, [binary] + kit.MODEL_FLAGS)
        self.assertEqual(run.timeout_seconds, kit.MODEL_TIMEOUT_SECONDS)

    def test_the_argv_holds_no_at_sign_so_that_stdin_is_the_only_place_text_travels(self):
        run = self.claude().model_run()

        for argument in run.argv:
            self.assertNotIn("@", argument)

    def test_the_core_runs_the_claude_adapter_with_a_cleaned_prompt_and_returns_the_output_untouched(self):
        returned = "- Updated @notes.md for alice@example.test\n"
        program = kit.FakeProgram(self.bin_dir, "headless-model", stdout=returned)
        self.use_env(WORKLOG_CLAUDE_BIN=program.path)
        prompt = "[worklog-report-job]\nReview @notes.md and ping bob@example.test\n"

        result = self.run_model(self.claude(), prompt)

        self.assertEqual(result, returned.strip())
        calls = program.calls()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["argv"], kit.MODEL_FLAGS)
        self.assertEqual(calls[0]["skip"], "1")
        self.assertNotIn("@", calls[0]["stdin"])
        self.assertEqual(len(calls[0]["stdin"]), len(prompt))
        self.assertEqual(calls[0]["stdin"].splitlines()[0], "[worklog-report-job]")


if __name__ == "__main__":
    unittest.main()
