# Privacy: what worklog reads, sends and keeps

Claude Code keeps a transcript of every session on your computer. Worklog reads them from `~/.claude/projects`, or
from `$CLAUDE_HOME/projects` when `CLAUDE_HOME` is set where worklog runs. `install` does not pass `CLAUDE_HOME` to
the weekly job, so the job reads `~/.claude/projects` unless its scheduler sets the variable. Worklog does not read
`CLAUDE_CONFIG_DIR`. It reads the transcripts to write a weekly report of your work. It stores no copy of them. Once a
week, and whenever you ask for a report, it sends a digest of the work to the model provider, so that a model can
write the report. This page is the one place that says what is read, what leaves the machine and what is kept. The
[README](README.md) says how to install worklog.

## What is read

Worklog reads nothing until you run `worklog install`, or run `worklog digest` or `worklog report` yourself. Enabling
the plugin starts nothing, and nothing runs when a session ends. `worklog uninstall` stops all automatic reading and
sending.

A run reads the transcripts that changed since the period it covers began. The job covers the time since the newest
weekly report, at most 14 days back from the Friday that closed, up to that Friday at 17:00 local time. A request covers
that time up to now, or the range you give with `--from` and `--to`.

Worklog reads sessions in every project and directory, except throwaway sessions: those that ran in a folder inside
`/tmp`, `/private/tmp` or `/private/var`, or inside a `.cache` folder. A folder whose name only begins like these,
such as `/tmp-build`, counts as throwaway too. Worklog never opens a throwaway transcript. To pick the transcripts to
read, and to tell whether a range reaches back further than the transcripts that remain, every run looks at the time
each transcript last changed, throwaway ones included, and at nothing else in them. `worklog save` opens no
transcript, and `worklog digest --dates`, which prints only the time, the span of the preview and the week that
closed last, neither opens nor lists any.

From each session, the digest takes these facts, and no more. They come from the part of the session inside the
period, except the working directory and the repository name, which come from the whole session, and the branch when
that part has none:

- The session id, the name of Claude Code's project folder for the session, the working directory and the name of the
  Git repository that contains it (the last part of its path), the Git branch, and the start and end time.
- The number of prompts you typed, and the first 5 of them, each cut to its first 300 characters.
- The text of your latest `/goal` command, cut to 400 characters.
- Claude's last reply, cut to 800 characters.
- Jira-style ticket keys (such as `ABC-123`) found in your prompts and in Claude's replies.
- Web addresses of merge requests and pull requests found in Claude's replies and in tool output.
- The subject line of each Git commit that tool output shows, whatever its length.
- The number of files Claude edited, not their names.
- A kind: `work`, `report` (a session that ran the weekly report) or `empty`. Only sessions of kind `work` reach the
  digest.

The session in which you set worklog up is read like any other. Worklog runs `git` on a session's working directory to
find the repository name.

### Leaving a session out

Type `/worklog:skip` in a session, and worklog leaves that whole conversation out of every report, preview and range
written after that. This holds for the entries before the command too, and for a copy of the conversation that keeps
the command. Reports already written are unchanged. A new conversation, also one started with `/clear`, is reported
again. So is a conversation forked after `/compact`, with its new work only: worklog does not count the summary that
`/compact` writes, although it can quote your prompts. Of the summary it reads only the time, working directory and
branch stamped on it, as for any entry, and anything else in the fork is read like any other entry. `/worklog:skip`
typed in the fork leaves the fork out too.

Worklog still reads a skipped session to find the command. Nothing of its content reaches a digest, a report or the
model. Each run that reads transcripts (the job, `digest` and `report`) writes one line to `logs/worklog.log` for every
skipped session that has entries in the period; the line names the session id and the project folder.
`worklog digest --json` gives their number.

One date of a skipped session can show. A range that starts before the oldest transcript gets a sentence about
transcripts that may be gone, and it names the time that the oldest transcript last changed. That transcript can be a
skipped or a throwaway session's. A range digest, and so the model prompt and the report, carries the span and that
sentence. `worklog digest --json` gives the same time as `oldest_available`.

## Where files are kept

The data directory is `WORKLOG_HOME` when set, else `$XDG_DATA_HOME/worklog` when `XDG_DATA_HOME` is an absolute path,
else `~/.local/share/worklog`. It holds:

- `reports/`, with these files:
  - `<Friday>.md`, the weekly report. Only a file named for a Friday counts as the report of that week.
  - `<Friday>.draft.md`, the draft of the week that is open, and `<from>--<to>.md`, a report of a range. Neither
    counts as a weekly report. A new draft, from `save` or `report`, replaces the old one, edited or not, and `--force`
    replaces a range report.
  - `<name>.digest.md`, the digest saved in place of a report when its model run failed. A failed run replaces the
    digest of the same name.
- `logs/worklog.log`, which holds error messages, the line for each skipped session, the line that names a stretch of
  work that no report covers, and a line when the link moves
- `config.json`, which holds the saved model program

Directories that worklog creates in the data directory, and the data directory itself, are readable only by you (mode
0700), and so are the files it writes (mode 0600). A directory that already exists keeps its mode. The files that
launchd or cron write in `logs/` get the mode that the scheduler gives them. Their directory, `logs/`, is created with
mode 0700 by `install`.

Session files and a state file that an earlier version of worklog wrote in this directory stay as they are. This
version does not use, change or delete them.

## What leaves the machine

Reading uses no network.

A digest can leave the machine in two ways.

**The weekly job and `worklog report`.** Both send a digest to the model provider through your own `claude` program:
the one named by `WORKLOG_CLAUDE_BIN`, else the one that `install` saved. Worklog does not search PATH for it; with
neither, the report fails and nothing is sent. The program runs as `claude -p` with no tools and with
`--no-session-persistence`, so it saves no session. The prompt goes in on standard input, and the run stops after 15
minutes. The prompt holds the report rules of the plugin (`$CLAUDE_HOME/skills/weekly-report` instead, when
`CLAUDE_HOME` is set where worklog runs, which the job needs its scheduler to do) and a digest of the sessions of kind
`work` in the period. A period without such sessions needs no model run, and nothing is sent. For each session the
digest has:

- the date, the branch and the ticket keys
- the number of prompts and of files edited
- the goal, the kept prompts, the last reply and the commit subjects
- the merge request addresses

Sessions are grouped under the repository name, or when there is none under the working directory's name, or else the
project folder's. The
digest has no session id and no transcript path. In the prompt, every `@` is replaced by a look-alike character (`＠`)
so that `claude` does not open a file for it.

**A digest printed in a Claude Code session.** When `worklog digest` runs inside a session, whether you run it or
Claude does, its output becomes part of that session. It goes to the model provider like everything else in the
session, Claude Code saves the session as usual, and the `@` replacement does not apply. The report skill first runs
`worklog digest --dates`, which reads no session, and then `worklog digest --json` only for the span your request is
about. So a question about another time puts no work from outside that span into the session, although that run still
opens the transcripts that changed after the span began.

The digest is made of your prompts, Claude's last replies and commit subjects, as they were written but cut to the
lengths above. The text digest, which the job and `worklog report` send, also turns line breaks into spaces. Worklog
does not look for secrets and does not remove them. To read what would be sent, run `worklog digest`, with the same
`--from` and `--to` as the report. Without them it shows the work since the newest weekly report, up to now, where the
job's digest ends at the 17:00 of its Friday. The prompt differs from that output only in what is added: the report
rules, a short instruction for the unattended job, a marker line and the `@` replacement.

The finished report stays on your computer. A notification (through `osascript` or `notify-send`, when one is installed)
says that a report is ready or has failed, and names its Friday or its range.

## When a digest is sent

`worklog install` can start the job at once. launchd runs it as soon as it loads the job (and at each later load, such
as a login). On systemd the job may start at once, because `enable --now` is called, but this was not checked. On
cron the job runs at the next scheduled time and each time the computer starts. A digest can therefore be sent as
soon as you install, when the Friday that closed last has no report yet and there is work since your newest report,
at most 14 days before that Friday.

After that the job runs three times a week, in local time: Friday 17:05, Monday 09:00 and Tuesday 09:00. The Friday run
writes the report. The Monday and Tuesday runs only catch up when the Friday run did not go through. When Friday's
report exists, they do nothing. A Friday run that was missed because the computer was off or asleep can also start late,
when the computer is back on, whatever the day. systemd does it once it is running again (`Persistent=true`), and
launchd does it after the computer wakes. cron does it only at the next start of the computer (`@reboot`) or at its
next time.
A run sends a digest only when `reports/<Friday>.md` for the Friday that closed last does not exist, and only when its
period has work sessions. If the model run fails, the run saves the digest as `<Friday>.digest.md`, and the next run
sends it again.

A preview or a range that you ask for with `worklog report` sends a digest at that moment, and it never stops the job
from reporting the week.

## What is deleted

Worklog deletes nothing from the data directory: not reports, digests, logs or `config.json`. It replaces the files
named under "Where files are kept" in the cases given there. A report written for a Friday whose name holds a link to
nothing replaces that link, and `install` rewrites `config.json` to hold the model program, keeping its other keys.
The log is only added to. `uninstall` removes the job and the link, and nothing else. Claude Code decides how long it
keeps transcripts. A report can only cover what the transcripts still hold, and a range that starts before the oldest
transcript says so.

## Stopping worklog and deleting its data

Run `worklog uninstall` before you disable or remove the plugin. Disabling the plugin does not stop the job.
The job goes on reading transcripts and sending digests for as long as the plugin's files are on the disk. `uninstall`
removes the job and the link `~/.local/bin/worklog` and leaves your data in place.

To delete the data, run `worklog uninstall` first, then remove the data directory described above. `install` and
`uninstall` print its path. With the default location:

```sh
rm -r ~/.local/share/worklog
```
