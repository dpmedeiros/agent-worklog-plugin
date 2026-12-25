# Tests

Both suites need Python 3.9 or later and its standard library. The acceptance tests also need `git` and the usual
command-line tools in `/usr/bin` or `/bin`. The code must run on 3.9, so test there and on a current version. Run
everything from the repository root.

```sh
python3 -B -m unittest discover -s tests/unit -t tests/unit
WORKLOG_PLUGIN_CLI="$PWD/scripts/worklog" python3 -B -m unittest discover -s tests/acceptance -t tests/acceptance
```

`-B` matters: compiled files hold paths of your home directory, and `test_package.py` fails when it finds one.

One module, or all modules of a suite with six at a time. For the acceptance tests, export `WORKLOG_PLUGIN_CLI` as
above and write `tests/acceptance` in place of `tests/unit`:

```sh
python3 -B -m unittest discover -s tests/unit -t tests/unit -p test_crontab.py
ls tests/unit | grep '^test_' | xargs -P 6 -I{} python3 -B -m unittest discover -s tests/unit -t tests/unit -p {}
```

## What each suite is for

- `tests/unit` checks parts: the reader of Claude Code transcripts, the span of a report, the model run, notifications,
  `install` and `uninstall`, and the package files (manifests, skills, links, no personal data). Some tests import the
  modules in `lib/worklog`; others start `scripts/worklog`.
- `tests/acceptance` checks the program from outside. It starts `scripts/worklog` and looks at the output and the files.
  Where both can do the same, it compares the plugin with the reference program; other expected results are literal.
- `tests/reference/worklog-frozen` is the reference program: a frozen copy of the single script that this plugin was
  made from. Only its default path of the model program was replaced by a neutral one. The acceptance tests stop when
  its SHA-256 is not the one in `wl_acc_support.py`. Do not change, install or use it: it still stores session records,
  which the plugin does not.

Helpers of the unit tests: `contract_kit.py` (temporary home, fake programs, transcript lines), `session_kit.py` (whole
transcripts, a fixed clock and time zone), `scheduling_kit.py` and `guarded_entry.py` (installs). Helpers of the
acceptance tests: the `wl_acc_*.py` files; the text at the top of `wl_acc_support.py` explains the method.

## Environment variables

You set these:

- `WORKLOG_PLUGIN_CLI`: the entry point that the acceptance tests run. They fail without it.
- `WORKLOG_PLUGIN_ROOT`: the plugin directory that the acceptance tests copy; found from the entry point if unset.
- `WORKLOG_REFERENCE_CLI`: another path of the reference program, whose content must be the same.
- `WORKLOG_ACC_JSON_KEY_ORDER`: `ignore` compares JSON output without regard to the order of its keys.
- `WORKLOG_UT_REPO`: another checkout for the unit tests. The default is the one that holds them.

Both suites set these for the program and ignore the values of your shell:

- `HOME`, `CLAUDE_HOME`, `WORKLOG_HOME`, `XDG_DATA_HOME`, `XDG_CONFIG_HOME`: temporary directories, or unset.
- `WORKLOG_NOW`: the current local time, such as `2026-12-22T12:00:00`; `TZ` fixes the time zone.
- `WORKLOG_CLAUDE_BIN`: the model program, a stand-in or unset.
- `WORKLOG_NO_NOTIFY`: `1` turns notifications off.

## Isolation and stand-ins

No test needs an account, a network or a real transcript. All transcripts are synthetic; keep them free of real names,
hosts and projects. Both suites work in scratch home directories with fake schedulers, a fake crontab and a fake model.
In the unit tests:

- A test that starts a model by mistake fails: `WORKLOG_CLAUDE_BIN` and the first `claude` on PATH only record the call.
- Tests of `install`, `uninstall` and the link run in a `World` of `scheduling_kit.py`, with fake `launchctl`,
  `systemctl` and `crontab`. `guarded_entry.py` stops the program before it starts a program or changes a file outside
  the temporary directory, and the test fails.
- Notification tests put only fake `osascript` and `notify-send` programs on PATH.

In the acceptance tests:

- Each program gets an environment made from nothing. The model is a shell script that keeps what it was given.
- `install` and `uninstall` are not started when a directory or a scheduler program is outside the temporary directory.
  Nor are `weekly`, `digest`, `report` and `save` when `HOME` is outside, because they can move `~/.local/bin/worklog`.
- Notifications are off. A test that turns them on is refused unless PATH holds test directories only.

## Evaluations

The tests cannot show whether a model follows the skills. The evaluations do that with real model runs, which cost
money. [evals/README.md](../evals/README.md) says how to run them.

## Known behaviors that the tests leave open

- A conversation forked after `/compact` starts with entries copied from the old one, which keep their time. Its
  `start` in `digest --json` can therefore be earlier than its first prompt.
- A directory with the name of a weekly report stops that report: `weekly` logs a line, sends no notification and ends
  with status 1 on every run until you move the directory away.
- `install --scheduler` with an unknown word is a usage error with status 2.
- `save` works out its span when it runs, so a digest printed before the Friday close can have had another span.
- When a range starts before the oldest transcript, the sentence about deleted transcripts is fixed and must hold the
  date. Whether a time follows the date is free, and so is the wording when there are no transcripts at all.
- The text of notifications for `report` is free, apart from its dates and "ready" or "failed".
- The transcript reader passes on assistant text with its outer white space, an entry without signals, an empty time
  stamp and repeated edits of a file, and drops a shell command that is not text. The digest made from it is tested.
- A `BEGIN` marker inside the crontab block counts as a broken block, so `install` with cron refuses.
- Checks of documents show that words are present, not that they are true. Link checks ignore the heading after `#`.
- The check for program paths below the home directory misses a path that the code joins from parts.
- Real launchd, systemd and cron runs, macOS and WSL2 are not covered.
