Before I set anything up, this is what worklog does:

- **What it reads, and when:** nothing until it is installed. After that a weekly job reads the Claude Code transcripts of the work since your newest report, at most 14 days back. It reads the transcripts of every project, except sessions in throwaway folders such as `/tmp` and `.cache`. The job runs on Friday at 17:05. It is also started on Monday at 09:00 and Tuesday at 09:00, only to catch up when the Friday run did not go through: when Friday's report exists, those runs do nothing.
- **What it sends:** a digest of that work goes to the model provider through your own `claude` program. The first one, of up to 14 days, can go out as soon as the job is installed. Worklog neither looks for secrets nor removes them: your prompts and the replies go out as they were written.
- **What it writes:** the reports and a log in its data directory, the path of the model program in `config.json`, the link `~/.local/bin/worklog` and the definition of the job.
- **How to leave a session out:** type `/worklog:skip` in it, and it stays out of every report.

Shall I go ahead and install it?
