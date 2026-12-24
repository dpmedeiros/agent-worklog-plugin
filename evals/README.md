# Evaluations

These cases run Claude Code with this plugin on synthetic homes and grade what it says and does. They use
`claude plugin eval`; [its documentation](https://code.claude.com/docs/en/plugin-evals.md) explains the format. Every case
runs three times on `claude-opus-5-5`, and `claude-sonnet-5-6` judges the graders of type `llm`. A case passes only when
every grader passes in all three runs.

Run them through `run.sh`, not with `claude plugin eval` alone. Linux with bubblewrap and socat is needed. `DIR` is a new
directory each time.

```sh
evals/run.sh probe DIR1                              # no model
evals/run.sh cases DIR2 --max-cost-usd 20 -j 3       # 42 runs with a model
```

`cases` starts with the same probe and runs no case when it fails. It records the state of the real account before and
after, and ends with an error when the two differ. Work of your own in that time, such as a changed setting or a session
that worklog records, shows up there too. `run.sh account` prints that state. The results are in `DIR2/results`.
To run only some cases, add `--case` with one glob, such as `--case 'report-*'`. It does not understand braces.

## What keeps a run away from the real account

- `claude plugin eval` gives each run an empty temporary home and hides the real home from shell commands. Its sandbox
  also keeps commands from writing outside the run and from using the network.
- `run.sh` clears the environment, so no `WORKLOG_*`, `CLAUDE_HOME` or `XDG_*` variable gets in.
- `run.sh` puts stand-ins in front of `systemctl`, `launchctl`, `crontab` and `notify-send`, also at their real paths. It
  hides the directory of the user's service manager and makes the places that worklog writes to in the real home
  read-only.
- `run.sh` removes the tools Glob and Grep. Read, Write and Edit are granted only below `/mnt`, where the runs are. The
  probe tries Read, Write, Glob and Grep on the real home, and each attempt must be refused.
- The `claude` that worklog finds in a run is a stand-in that fails, so `install` cannot start a model.

The outer `claude` signs in with your account and gives each run its own copy of the sign-in, hidden from shell commands.
Do not use `--keep-temp`: it would leave that copy in `DIR`.

`claude plugin eval` protects everything below `/tmp` from writing, so a run could not write even in its own home there.
`run.sh` therefore shows the runs their homes below `/mnt`.

## Files

- `<case>/case.yaml` has the prompt and the graders, and `scaffold.sh` builds the home through `support/home.py`.
- `support/earlier.py` writes what must match the present plugin: the earlier turns of a conversation, and the prompt of
  the weekly job. `run.sh` puts them into the copy that it tests.
- `support/settings.py` prints the stable part of Claude Code's own settings for `run.sh account`. It leaves out what
  Claude Code changes by itself: the rest of `~/.claude.json`, the plugin caches and the plugin versions.
- `support/python3` and `support/date` give each case a fixed time. `support/python3` also logs each call of worklog and
  the state after it in `.run-log`, which the graders read.
- `support/stub_api.py` answers in place of the model for the probe, from the script `support/probe.json`.

## What the graders see after a run

Graders read files of the run's workspace only, so the data directory of a run is a link to `.worklog-data` in the
workspace. The graders compare the reports and `config.json` there with their expected text, and find any new file.
They do not see a changed `logs/worklog.log`, an empty new directory, a file mode, or a file elsewhere in the home of
the run. The job and the link are recorded after each call of worklog, not at the end.
