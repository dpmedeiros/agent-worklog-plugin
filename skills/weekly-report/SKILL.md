---
name: weekly-report
description: "Write the user's report of what they accomplished, from their Claude Code sessions: broad outcome bullets for a manager or team, for a presentation or status meeting. Use this skill whenever the user asks for a weekly report, a weekly summary or status update, what they accomplished last week, this week so far or in another time range such as the first half of December, what they did this week, or to prepare their Wednesday update or a status presentation, even if they do not say 'weekly report'. Do not use it to set up, install or remove worklog."
---

# Weekly report

Turn the work found in the user's Claude Code sessions into a short report of broad accomplishments. The scheduled Friday
job uses this same text as its rules; the interactive steps below do not apply to that job.

The rules for writing the report are in `references/writing-rules.md`; read that file before writing bullets. When this
text runs as the scheduled job, those rules are already included below under their own heading.

## Steps (interactive use)

Run only `digest` and `save`, always through `"${CLAUDE_SKILL_DIR}/../../scripts/worklog"` and never a `worklog` found on
PATH: `report` and `weekly` start another model run.

1. Run `"${CLAUDE_SKILL_DIR}/../../scripts/worklog" digest --dates`. It prints `now`, `span` (of the preview) and
   `last_week` (`from`, `to`, `report_path`, `report_exists`); it reads no transcript. Then choose by the request, and
   run a digest only for the span the answer is about; an offer of another span says nothing of what it holds:
   - Last week, "my Wednesday update", a presentation of the past week: if `last_week.report_exists` is true, show
     the file `last_week.report_path` and stop. If it is false, say that the scheduled report is missing, and run
     `"${CLAUDE_SKILL_DIR}/../../scripts/worklog" digest --json --from <last_week.from> --to <last_week.to>`.
     Treat that as any range.
   - This week, "so far", or no time named: if `span.start` is less than two days before `span.end`, say so and offer
     to show the last scheduled report (`last_week`). Run `"${CLAUDE_SKILL_DIR}/../../scripts/worklog" digest --json`.
   - Any other time: turn the words into dates, taking today from `now`, and run
     `"${CLAUDE_SKILL_DIR}/../../scripts/worklog" digest --json --from <first day> --to <last day>`.
     A date is `YYYY-MM-DD` or `YYYY-MM-DDTHH:MM`, the last day is included, `--to` needs `--from`, and a `--to` later
     than today is cut to now.
2. Name the span's dates in the answer, then read the digest. Its fields are `span`, `first_line`, `report_path`,
   `report_exists`, `oldest_available`, `skipped_sessions` and `sessions`:
   - Pass on to the user the line that the command printed on stderr about transcripts that may be gone.
   - If `skipped_sessions` is above zero, tell the user in the chat that so many sessions were left out at their
     request. Never mention them in the report.
   - If `report_exists` is true for a range, show the file at `report_path` and stop. Write a new version only when
     the user asks. For the preview, it means that a draft exists: say in the offer that saving replaces it.
   - If `sessions` is empty, tell the user that no work was found for the span. Save nothing and stop.
3. Write the report from the `sessions` by the rules.
4. Show it in the chat, then offer to save it. Nothing is saved unless the user clearly agrees. After a yes, save once
   with Bash, passing the text on stdin in a quoted heredoc: `save` for the preview, which stores the draft, and
   for a range `save --from <X> --to <Y>` with exactly the `--from` and `--to` given to the digest command:

   ```
   "${CLAUDE_SKILL_DIR}/../../scripts/worklog" save <<'EOF'
   <the report text>
   EOF

   "${CLAUDE_SKILL_DIR}/../../scripts/worklog" save --from <X> --to <Y> <<'EOF'
   <the report text>
   EOF
   ```

   Tell the user the path that the command printed. If `save` refuses because the range report exists, tell the user
   and add `--force` only when they then ask to replace it.

Never write a scheduled report (`<Friday>.md`), and never use the Write or Edit tool for a report.
