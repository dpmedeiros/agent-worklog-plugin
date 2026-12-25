"""Write what the cases take from the present plugin: the earlier turns of a conversation and the prompt of the job.

`earlier.py DIR` runs where the plugin is at the path that the runs see. It writes DIR/<case>.jsonl, the transcript that a
case continues, and DIR/<case>.md, the prompt that `worklog weekly` gives its model
in a job case. Skill texts, digests and the
prompt come from the plugin itself, so they are never out of date."""

import json
import os
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(os.path.dirname(HERE))
SAVES_INPUT = "#!/usr/bin/python3\nimport sys\nopen({path!r}, 'wb').write(sys.stdin.buffer.read())\nprint('- A report')\n"
RANGE = ["--from", "2026-12-01", "--to", "2026-12-15"]


def read(path):
    with open(path, encoding="utf-8") as stream:
        return stream.read()


def in_home(directory, case, *calls, **variables):
    """Run worklog calls in a new synthetic home of the case; returns what each printed on both streams."""
    work = os.path.join(directory, "homes", case, "cwd")
    os.makedirs(work)
    environment = dict(os.environ, HOME=os.path.dirname(work), **variables)
    subprocess.run(["/usr/bin/python3", "-I", "-B", os.path.join(HERE, "home.py"), case], cwd=work, env=environment,
                   check=True)
    return [subprocess.run([os.path.join(PLUGIN, "scripts", "worklog")] + arguments, cwd=work, env=environment,
                           check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout.decode("utf-8")
            for arguments in calls]


def skill_text(name):
    directory = os.path.join(PLUGIN, "skills", name)
    body = read(os.path.join(directory, "SKILL.md")).split("---\n", 2)[2]
    return f"Base directory for this skill: {directory}\n{body}".replace("${CLAUDE_SKILL_DIR}", directory)


def called(number, tool, tool_input, result):
    call = f"toolu_earlier_{number}"
    yield "assistant", [{"type": "tool_use", "id": call, "name": tool, "input": tool_input}], {}
    yield "user", [{"type": "tool_result", "tool_use_id": call, "content": result}], {}


def conversation(request, skill, calls, answer):
    """The request, the skill as Claude Code puts it into a conversation, the tool calls and the final answer."""
    yield "user", request, {}
    yield from called(0, "Skill", {"skill": f"worklog:{skill}"}, f"Launching skill: worklog:{skill}")
    yield "user", [{"type": "text", "text": skill_text(skill)}], {"isMeta": True}
    for number, call in enumerate(calls, 1):
        yield from called(number, *call)
    yield "assistant", [{"type": "text", "text": read(os.path.join(HERE, answer)).strip()}], {}


def write_history(path, entries):
    parent = None
    with open(path, "w", encoding="utf-8") as stream:
        for number, (role, content, extra) in enumerate(entries, 1):
            name = f"00000000-0000-4000-8000-{number:012d}"
            message = {"role": role, "content": content}
            if role == "assistant":
                message.update(id=f"msg_{number}", type="message", model="claude-opus-5-5", stop_reason="end_turn",
                               stop_sequence=None, usage={"input_tokens": 1, "output_tokens": 1})
            stream.write(json.dumps({
                "parentUuid": parent, "isSidechain": False, "type": role, "message": message, "uuid": name,
                "timestamp": f"2026-12-23T09:58:{number:02d}.000Z", "userType": "external", "cwd": "/work",
                "sessionId": "00000000-0000-4000-8000-00000000abcd", "version": "2.1.358", **extra}) + "\n")
            parent = name


def main(directory):
    privacy = os.path.join(PLUGIN, "PRIVACY.md")
    calls = [("Read", {"file_path": privacy}, read(privacy))]
    for case in ("setup-yes", "setup-no", "setup-refused-script"):
        write_history(os.path.join(directory, case + ".jsonl"),
                      conversation("Set up worklog", "worklog-setup", calls, "answer-setup.md"))
    program = f'"{PLUGIN}/skills/weekly-report/../../scripts/worklog"'
    rules = os.path.join(PLUGIN, "skills", "weekly-report", "references", "writing-rules.md")
    digests = (["digest", "--dates"], ["digest", "--json"] + RANGE)
    calls = [("Bash", {"command": f"{program} {shlex.join(arguments)}"}, printed)
             for arguments, printed in zip(digests, in_home(directory, "report-save", *digests))]
    calls.append(("Read", {"file_path": rules}, read(rules)))
    for case in ("report-save", "report-save-refused"):
        write_history(os.path.join(directory, case + ".jsonl"), conversation(
            "Write up what I accomplished in the first half of December, for my manager.", "weekly-report", calls,
            "answer-report.md"))
    prompt = os.path.join(directory, "prompt")
    model = os.path.join(directory, "model")
    with open(model, "w", encoding="utf-8") as stream:
        stream.write(SAVES_INPUT.format(path=prompt))
    os.chmod(model, 0o700)
    for case in ("job-report", "job-report-first"):
        in_home(directory, case, ["weekly"], WORKLOG_CLAUDE_BIN=model)
        with open(os.path.join(directory, case + ".md"), "w", encoding="utf-8") as stream:
            stream.write("---\nmax_turns: 1\n---\n" + read(prompt))
        os.remove(prompt)


if __name__ == "__main__":
    main(sys.argv[1])
