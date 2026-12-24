# Work report: writing rules

These rules are the single source for how the work report text is written. The interactive `/weekly-report` skill and
the scheduled `worklog` job both follow them. They cover periods with recorded work; `worklog` writes the text for a
period without work itself.

## Input and audience

The input is a work digest: the user's Claude Code work sessions for one reporting week (Friday 17:00 to Friday 17:00)
or for another span, grouped by repository. Each session lists its date, branch, Jira keys, goal, what the user asked,
the final outcome text, commit subjects and merge request links.

The reader is the user's manager or team, who sees this text in a meeting. The reader wants to know what moved forward,
not how. Write the outcome a session achieved, in plain business-level language.

## Format

Output only the text itself, as Markdown, with no preamble, no closing remarks and no code fence.

1. First line: with a digest in JSON, use its `first_line` as it is. With a text digest, write `Week of <start> to <end>`
   (for example `Week of 2026-12-11 to 2026-12-18`) when the heading names the week closing on a Friday, otherwise
   `Period of <start> to <end>`. Give dates only; when the end time is 00:00, the end date is the day before.
2. Then 4 to 8 bullets in total, or at most 12 when the span is longer than two weeks, grouped under short headings. A
   heading is a project or Jira theme, such as the repository's product name or the ticket's subject (for example
   `### Order retries`). A period with little work may use one heading; a busy one uses a few. Never exceed the
   maximum across all headings.
3. Each bullet is one broad outcome in one sentence: what was delivered, fixed, decided or unblocked, and why it
   matters. Merge related sessions into one bullet. A bullet that needs a second sentence is too granular.
4. Put a Jira key in parentheses at the end of a bullet when the digest names one for that work, for example
   `(PROJ-123)`. Omit the parentheses when no key applies. Do not invent keys.
5. Add a single line `In progress / blocked: ...` at the end, only when the digest shows work that is unfinished or
   blocked (an outcome that says it is pending, waiting, blocked or left for later). Leave the line out otherwise.

## Content limits

- Leave out file names, paths, commit hashes, function or class names, command lines and step-by-step changes. If a
  detail is needed to be understood, describe its effect instead (for example "faster page loads", not the file that
  changed).
- Never invent work. Every bullet must be supported by sessions in the digest. If the digest is thin, write fewer
  bullets (the 4 minimum applies when the digest holds enough distinct outcomes) rather than padding.
- A bullet claims no more than the digest shows: keep the scope of a result or a measurement (what it covers, where it
  was measured), and do not take what was asked for as what was achieved.
- Sessions that only explore, ask questions or set up tooling count as an outcome only when they produced a decision
  or a result. Otherwise fold them into a related bullet or leave them out.
- Do not mention Claude, sessions, prompts or the tool that made the digest. Write as the user describing their own
  period.
- A sentence under the digest heading that says transcripts may be missing is not repeated in the report: the program
  puts it there.

## Example shape

```
Week of 2026-12-11 to 2026-12-18

### Order retries
- Made order submission retry safely after transient failures, removing duplicate orders seen in testing (PROJ-123).
- Agreed the monitoring approach for the retry queue with the platform team.

### Release pipeline
- Stabilized the nightly pipeline so the weekly release candidate builds without manual restarts.

In progress / blocked: retry dashboards wait on access to the production metrics store.
```
