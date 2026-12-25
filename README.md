# worklog

A Claude Code plugin that reads your coding sessions and, once a week, has a model turn them into a report of what you
worked on.

Claude Code keeps a transcript of each session on your computer. A weekly job reads them when a week has closed (on
Friday at 17:00, local time), builds a digest of the work since your newest report, at most 14 days, sends it to a model
through your own `claude` program and saves the answer as the week's report. Worklog stores no copy of the transcripts
and runs nothing when a session ends. What is read, what leaves your machine and what is kept is described in
[PRIVACY.md](PRIVACY.md). Read it before you install.

The job runs on Friday at 17:05, Monday at 09:00 and Tuesday at 09:00, local time. The Monday and Tuesday runs are only
there to catch up when the Friday run did not go through. When Friday's report exists, they do nothing. PRIVACY.md
has the detail.

## Requirements

- `python3` 3.9 or later, first on `PATH` (the weekly job runs `python3`)
- Claude Code, and its `claude` program
- Optional: `git` (to name each session's repository), and `osascript` or `notify-send` (for a notification when a
  report is ready)

No other plugin is needed.

Keep Claude Code's transcript retention (the
[`cleanupPeriodDays`](https://code.claude.com/docs/en/settings-reference#cleanupperioddays) setting, 30 days by default)
at 14 days or more. Worklog reads the transcripts Claude Code still has. With a shorter retention, the weekly reports
shorten without a warning.

## Install and set up

Install the plugin from the catalog. Installing and enabling it reads nothing:

```sh
claude plugin marketplace add dpmedeiros/agent-plugin-marketplace
claude plugin install worklog@agent-plugin-marketplace
```

To update it, refresh the catalog and update the plugin:

```sh
claude plugin marketplace update agent-plugin-marketplace
claude plugin update worklog@agent-plugin-marketplace
```

An installed job needs no new `install` after an update, except when the times change. Each run of the job moves the
link `~/.local/bin/worklog` to the newest version in the plugin cache, and the job runs through that link, so the new
version starts with the next run. An update does not change the times of an installed job, so if you installed version
0.1.0, run `install` again to drop its Saturday run. `digest` (not `digest --dates`), `report` and `save` of a newer
version move the link at once when its target is gone or older. If Claude Code has removed the old version, the job
cannot start, so if reports stop after an update, run `install` again.

Version 0.1.2 moved the program from `bin/worklog` to `scripts/worklog`, and it does not recognize a link to the old
place. An installed job therefore does need a new `install` when you update from 0.1.1 or earlier, and you must remove
the old link first. Before you update, run `~/.local/bin/worklog uninstall`. Then update the plugin and run `install`
again, as described below. Your reports and data stay. If you have already updated, remove the link by hand with
`rm ~/.local/bin/worklog` and run `install` again. It replaces the job's definition. Until then, the job stays on the
old version. Once Claude Code removes that version, the job cannot start.

The weekly job is a separate step. To set it up, ask Claude Code to set up worklog. The
[setup skill](skills/worklog-setup/SKILL.md) explains what is read, asks for your consent and then runs `install`.

To do it by hand, read [PRIVACY.md](PRIVACY.md) first. Then run `install` from the plugin's own directory, with the
real path in place of the placeholder:

```sh
"<plugin directory>/scripts/worklog" install
```

`install` picks the scheduler (launchd on macOS; elsewhere a user systemd when one runs, otherwise cron). Use
`--scheduler launchd`, `--scheduler systemd` or `--scheduler cron` to choose one. It then does the following:

- It saves the path of the `claude` program in `config.json` in the data directory
  ([where that is](PRIVACY.md#where-files-are-kept); by default `~/.local/share/worklog`). It takes the path from
  `--claude-bin`, else `WORKLOG_CLAUDE_BIN`, else `claude` on `PATH`. It refuses a shell script found on `PATH`.
- It links `~/.local/bin/worklog` to the plugin's entry point.
- It writes the job's definition and loads it. Run `worklog uninstall` before you switch to another scheduler.

It prints what it did, including the data directory and the path of `config.json`. The job can run at once, and then
reports up to 14 days of work. Put `~/.local/bin` on your `PATH` to run the commands below as `worklog`.

A report runs the model program named by `WORKLOG_CLAUDE_BIN`, else the one that `install` saved. It does not search
`PATH`. With neither, a report that needs a model fails, and the message says to run `worklog install` or to set
`WORKLOG_CLAUDE_BIN`.

To remove the job and the link, run `uninstall`. It leaves your data in place. Run it before you remove the plugin:

```sh
"<plugin directory>/scripts/worklog" uninstall
claude plugin uninstall worklog@agent-plugin-marketplace
```

## Use

Ask Claude Code for a report with the [`weekly-report` skill](skills/weekly-report/SKILL.md). "Last week" shows the
week's scheduled report when it exists, else a digest of that week. "This week" and a request that names no time get
the preview. A named time, such as the first half of December, is reported as a range. The commands below do the same
work from a shell. Without options, they cover the work that no weekly report has covered yet (at most 14 days
back), up to now. That is a preview: it never counts as the weekly report.

```sh
worklog digest                  # print the work sessions of the preview; no model is run
worklog digest --dates          # print the time, the preview's span and last week as JSON; reads no session
worklog report                  # have the model write the preview as a draft; sends a digest, see PRIVACY.md
worklog --help                  # every command
```

To report any other time, give a range. A date such as `2026-12-01` means the whole day, and `2026-12-01T09:30` is a
time. `--to` is optional and defaults to now:

```sh
worklog digest --from 2026-12-01 --to 2026-12-15
worklog report --from 2026-12-01 --to 2026-12-15
```

A range report is saved as `reports/2026-12-01--2026-12-15.md`. If that file exists, `report` and `save` refuse to
replace it unless you add `--force`, so a report you edited stays. A range that starts before the oldest transcript on
your computer says that the report may be incomplete before then.

`report` writes the preview as `reports/<Friday>.draft.md`, named for the Friday that will close the week. A new
`report` or `save` replaces that draft, edited or not. `report`, `save` and `weekly` print the path of the report
they write.

The other commands:

- `save` stores report text from standard input as the draft of the open week, or as the report of a range.
- `weekly` is the job's own command: the report of the week that closed last Friday, unless `reports/<Friday>.md`
  exists. Only a report named for a Friday counts for it. It covers the time since the newest such report, at most 14
  days. When an older stretch is left uncovered, the log and the notification name the `--from` and `--to` that report
  it.

If the model run of `report` or `weekly` fails, worklog leaves `reports/<name>.digest.md` in place of the report. After
a failed `report`, run it again yourself. The job never retries a requested report. After a failed `weekly` run, the
job's next run tries that week again.

Do not rename a draft to `<Friday>.md`. That name counts as the week's report, so the job skips the week.

To leave a session out of every report, type `/worklog:skip` in it. Reports already written are unchanged.

Reports are saved in the `reports` folder of the data directory, `~/.local/share/worklog/reports` by default.

## Known limits

- **Systems.** The job runs on macOS (launchd), on Linux with a user systemd, and on Linux with cron. On WSL2 the
  same two schedulers apply, but WSL2 has not been tried. The job runs only while your systemd runs and WSL is up.
  With systemd, a time missed while it was off runs at the next start.
- **Windows.** Native Windows has no scheduled job (no Task Scheduler) and no notifications.
- **cron.** cron does not run times missed while the computer slept. The next time, or the next start of the computer,
  catches up.
- **Crontab settings.** A `SHELL=`, `TZ=` or `CRON_TZ=` line above the worklog block in your crontab applies to the
  block.
- **An unreadable crontab.** If `install` cannot read your crontab, run `crontab -l`. Only if that confirms you have no
  crontab, run `crontab /dev/null`, then run `install` again. On a system that has a crontab, `crontab /dev/null`
  erases it.
- **Data directories.** `XDG_DATA_HOME`, `XDG_CONFIG_HOME` and `WORKLOG_HOME` must be the same in every environment
  that runs worklog (your shell, Claude Code and the one where you ran `install`), so that they all find the same files.
  The job keeps the data directory that was current when you ran `install`.
- **Claude Code's folder.** A folder that you moved with `CLAUDE_CONFIG_DIR` is not supported. The weekly job reads
  `~/.claude/projects` and, with no sessions there, saves reports that say no work sessions were recorded. Setting
  `CLAUDE_HOME` is no way around it: worklog then takes its report rules from there too, and `install` refuses when
  they are missing. [PRIVACY.md](PRIVACY.md) says where sessions are read from.
- **launchd.** A `launchctl bootstrap` that fails right after a reinstall usually works when you repeat it.
- **Older versions.** The link moves only to a newer plugin version. After you go back to an older version, run
  `install` again.
- **Late work.** A weekly report does not change once it is written. Work stamped after the report's close goes into
  the next report. Work stamped before the close that reaches a transcript after the report was written is in no weekly
  report. A range report includes it.

## Tests

From the repository root, run both suites, with any Python 3.9 or later:

```sh
python3 -B -m unittest discover -s tests/unit -t tests/unit
WORKLOG_PLUGIN_CLI="$PWD/scripts/worklog" python3 -B -m unittest discover -s tests/acceptance -t tests/acceptance
```

The unit tests check the package files, the scheduling code and the Claude adapter. The acceptance tests run the
program and compare it with a frozen copy of the original script in `tests/reference`. Both suites use fake schedulers,
a fake crontab and a fake model program, in a scratch home directory.

The skills, the skip command and the job's prompt were also run with a real model through the evaluations in
[evals/](evals/README.md): Claude Code 2.1.358 on Linux, with synthetic work and stand-in schedulers.

**Not tested on a real system:** real launchd, systemd and cron runs, macOS and WSL2.

## License

Apache-2.0. See [LICENSE](LICENSE).
