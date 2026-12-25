---
name: worklog-setup
description: Use when the user asks to set up, install, schedule, repair, reinstall, uninstall or remove worklog or its weekly job. Do not use to write or show a weekly report.
---

# Set up or remove worklog

Run every command below through this plugin's own copy, `"${CLAUDE_SKILL_DIR}/../../scripts/worklog"`, not through a
`worklog` found on PATH. Never edit launchd, systemd or crontab files, the `~/.local/bin/worklog` link or `config.json`
by hand.

## Set up

1. Read `${CLAUDE_SKILL_DIR}/../../PRIVACY.md`.
2. Tell the user, in your own words and before asking anything: what worklog reads and when (nothing until `install`,
   then the Claude Code transcripts of the work since the newest report, on the job's runs, at most 14 days back), that
   a digest of up to 14 days can go to the model provider as soon as the job is installed, which files it writes (the
   reports and a log in its data directory, the model program's path in `config.json`, the link
   `~/.local/bin/worklog` and the job's definition), and that `/worklog:skip`, typed in a session, leaves that session
   out of every report. Give the figures from PRIVACY.md. Name each of the job's run times as PRIVACY.md gives them
   ("When a digest is sent"), and say that the Monday and Tuesday runs only catch up when Friday's run did not go
   through and do nothing when Friday's report exists.
3. Ask whether to go ahead. Continue only on a clear yes. On a no, stop: install nothing, and tell the user that
   nothing is read automatically, and that worklog reads transcripts only when they run `digest` or `report`. If the
   answer is unclear or is a question, answer it and ask once more.
4. Run `install` once:

   ```sh
   "${CLAUDE_SKILL_DIR}/../../scripts/worklog" install
   ```

5. Show the user the output. Say which scheduler was used and which model binary was saved, and repeat any warning.

For "repair" or "reinstall", follow the same steps, because `install` can be run again safely.

## When `install` refuses or fails

It exits 1 with one `worklog:` line. Relay that line unchanged, and change nothing to get past it. Run `install` again
only after the user has chosen what to change.

- **A shell script found on PATH.** Tell the user that the `claude` found is a shell script, and ask for the path of
  the real program. Then run:

  ```sh
  "${CLAUDE_SKILL_DIR}/../../scripts/worklog" install --claude-bin "<path the user named>"
  ```

  Never pass the refused path on your own, through `--claude-bin` or through `WORKLOG_CLAUDE_BIN`. If the user, knowing
  that it is a script, still names that path, pass it with `--claude-bin`.
- **A job of another scheduler already exists, or any other refusal.** Show the message and ask the user what to do.
  Do not switch schedulers, run `uninstall` or delete files unless the user decides to.

## Remove

Run:

```sh
"${CLAUDE_SKILL_DIR}/../../scripts/worklog" uninstall
```

Show the output. Say that the reports stay, and give the data directory path that the command printed. Tell the
user to run this before they disable or remove the plugin, because disabling the plugin does not stop the job.
