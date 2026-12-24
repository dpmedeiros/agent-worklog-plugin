"""Claude Code adapter: finds Claude Code transcripts, turns their entries into neutral ones and starts `claude -p`.

The adapter decides nothing about spans or kinds of session. It reports what each transcript entry holds, and the core
applies the rules. Standard library only, Python 3.9 compatible.
"""

import json
import os
import re
from typing import BinaryIO, Iterator, List, Optional

from worklog import core

REPORT_COMMAND = "weekly-report"
SKIP_COMMAND = core.PLUGIN_NAME + ":skip"  # the short name `skip` belongs to another plugin or to the user
PLUGIN_NAMESPACE = r"[A-Za-z0-9._-]+"  # one plugin name; the only place the namespace rule is written
REPORT_COMMAND_NAME = re.compile("(?:" + PLUGIN_NAMESPACE + ":)?" + REPORT_COMMAND)
# "/<ns>:weekly-report" typed as text counts only when the name ends there, so "/x:weekly-reporter" stays work.
TYPED_QUALIFIED_REPORT = re.compile("/" + PLUGIN_NAMESPACE + ":" + REPORT_COMMAND + r"(?![\w:-])")

SCRATCH_PROJECT_PREFIXES = ("-private-tmp-", "-tmp-", "-private-var-")
SCRATCH_PROJECT_MARKER = "--cache-"  # a working directory under a dot-cache folder
EDIT_TOOLS = ("Edit", "MultiEdit", "Write", "NotebookEdit")
SUBAGENT_TOOLS = ("Agent", "Task")
NOT_PROMPT_FLAGS = ("isMeta", "isCompactSummary", "isVisibleInTranscriptOnly")

BINARY_VARIABLE = "WORKLOG_CLAUDE_BIN"  # `install` in scheduling.py names the same variable and key
BINARY_CONFIG_KEY = "claude_bin"

AT_SIGN_STAND_IN = "＠"  # FULLWIDTH COMMERCIAL AT: looks alike, but the model program does not open it
MODEL_TIMEOUT_SECONDS = 900
MODEL_ARGUMENTS = [
    "-p", "--output-format", "text", "--no-session-persistence", "--permission-prompts", "none",
    "--strict-mcp-config", "--tools", "",
]

COMMAND_NAME = re.compile(r"<command-name>\s*/?([^<\s]+)\s*</command-name>")
COMMAND_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.DOTALL)
WRAPPER_START = ("<command-message>", "<command-name>")
WRAPPER_ELEMENT = re.compile(r"\s*<(command-message|command-name|command-args)>(.*?)</\1>", re.DOTALL)
NAME_TEXT = re.compile(r"\s*/?([^<\s]+)\s*")
RAW_GOAL = re.compile(r"^/goal(?:\s+(.*))?$", re.DOTALL)
WRAPPER_TAG = re.compile(r"<[a-z]+(?:[-_][a-z]+)+[ >]")
ANY_NAME = re.compile(r".*")
TRANSCRIPT_NAME = re.compile(r".*\.jsonl$")


# ---------------------------------------------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------------------------------------------

def claude_home():
    return core.expanded_path("CLAUDE_HOME", "~/.claude")


def claude_binary():
    """The model program: WORKLOG_CLAUDE_BIN when it is not empty, else `claude_bin` of config.json. PATH is not
    searched; `install` checks what it finds there.

    The file is read only when the variable does not decide. Raises core.ConfigError when the file is damaged and
    when neither names a program.
    """
    chosen = os.environ.get(BINARY_VARIABLE) or core.saved_text(core.read_config(), BINARY_CONFIG_KEY)
    if not chosen:
        raise core.ConfigError(f"no model program is set; run `worklog install` or set {BINARY_VARIABLE}")
    return os.path.abspath(os.path.expanduser(chosen))


# ---------------------------------------------------------------------------------------------------------------
# Transcript entries
# ---------------------------------------------------------------------------------------------------------------

def is_scratch_project(project_dir):
    return project_dir.startswith(SCRATCH_PROJECT_PREFIXES) or SCRATCH_PROJECT_MARKER in project_dir


def read_objects(stream):
    """Parsed JSON objects of a JSONL stream; lines that are not valid UTF-8 JSON are skipped silently."""
    for raw in stream:
        try:
            entry = json.loads(raw.decode("utf-8"))
        except ValueError:
            continue
        if isinstance(entry, dict):
            yield entry


def block_text(content):
    """Plain text of a message content value that is a string or a list of text blocks."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    texts = [block.get("text") for block in content if isinstance(block, dict)]
    return "\n".join(text for text in texts if isinstance(text, str))


def parse_command(text):
    """(name, arguments) when the text is a slash-command wrapper, else None."""
    name = COMMAND_NAME.search(text)
    if name is None:
        return None
    arguments = COMMAND_ARGS.search(text)
    return name.group(1), arguments.group(1) if arguments else ""


def is_report_skill(skill):
    """True for the weekly-report skill, plain or plugin-qualified ("x:weekly-report"); never a lookalike name."""
    return isinstance(skill, str) and (skill == core.SKILL_NAME or skill.endswith(":" + core.SKILL_NAME))


def is_wrapper_noise(text):
    """Text injected by Claude Code (hook output, reminders, local command output), not typed by the user."""
    return WRAPPER_TAG.match(text) is not None or text.startswith("[Request interrupted")


def non_empty_text(value):
    return value if isinstance(value, str) and value else None


def opens_with_report_command(text):
    """True when typed text starts with /weekly-report (any ending) or a namespaced /<ns>:weekly-report name."""
    return text.startswith("/" + REPORT_COMMAND) or TYPED_QUALIFIED_REPORT.match(text) is not None


def typed_signals(kind, text):
    """The signal for typed text, preceded by a report request when the text opens with the report command."""
    signals = [core.Signal("report_request", None)] if opens_with_report_command(text) else []
    signals.append(core.Signal(kind, text))
    return signals


def command_signals(name, arguments):
    signals = [core.Signal("command", name)]
    arguments = arguments.strip()
    if name == "goal" and arguments:
        signals.extend(typed_signals("goal", arguments))
    elif REPORT_COMMAND_NAME.fullmatch(name):
        signals.append(core.Signal("report_request", None))
    return signals


def prompt_text_signals(text):
    """The signals of one user text: a command wrapper, a typed /goal, a prompt, or nothing for wrapper noise."""
    stripped = text.strip() if isinstance(text, str) else ""
    command = parse_command(stripped)
    raw_goal = RAW_GOAL.match(stripped)
    if command:
        return command_signals(*command)
    if raw_goal:
        return command_signals("goal", raw_goal.group(1) or "")
    if stripped and not is_wrapper_noise(stripped):
        return typed_signals("prompt", stripped)
    return []


def user_block_signals(block):
    if block.get("type") == "text":
        return prompt_text_signals(block.get("text"))
    if block.get("type") == "tool_result":
        return [core.Signal("tool_output", block_text(block.get("content")))]
    return []


def user_signals(content):
    if isinstance(content, str):
        return prompt_text_signals(content)
    blocks = [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []
    return [signal for block in blocks for signal in user_block_signals(block)]


def edit_signals(tool_input):
    path = tool_input.get("file_path") or tool_input.get("notebook_path")
    return [core.Signal("file_edit", path)] if isinstance(path, str) and path else []


def tool_use_signals(name, tool_input):
    if not isinstance(tool_input, dict):
        return []
    if name in EDIT_TOOLS:
        return edit_signals(tool_input)
    if name in SUBAGENT_TOOLS:
        return [core.Signal("subagent", None)]
    if name == "Skill" and is_report_skill(tool_input.get("skill")):
        return [core.Signal("report_tool", None)]
    if name == "Bash" and isinstance(tool_input.get("command"), str):
        return [core.Signal("shell_command", tool_input["command"])]
    return []


def assistant_block_signals(block):
    if block.get("type") == "text":
        text = block.get("text")
        return [core.Signal("assistant_text", text)] if isinstance(text, str) else []
    if block.get("type") == "tool_use":
        return tool_use_signals(block.get("name"), block.get("input"))
    return []


def assistant_signals(content):
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
    blocks = [block for block in blocks if isinstance(block, dict)] if isinstance(blocks, list) else []
    return [signal for block in blocks for signal in assistant_block_signals(block)]


def leading_elements(text):
    """(tag, body) of each command-message, command-name and command-args element that opens the text, with only
    white space between them; free text ends them. An element inside another one is part of its body."""
    elements = []
    end = 0
    found = WRAPPER_ELEMENT.match(text)
    while found is not None:
        elements.append((found.group(1), found.group(2)))
        end = found.end()
        found = WRAPPER_ELEMENT.match(text, end)
    return elements


def leading_command_name(text):
    """The name in the top-level command-name element that opens the text, else None."""
    for tag, body in leading_elements(text):
        named = NAME_TEXT.fullmatch(body) if tag == "command-name" else None
        if named:
            return named.group(1)
    return None


def is_skip_command(text):
    """True when the text opens with a command wrapper that names the skip command. Only the top-level command name
    of the leading wrapper counts; a wrapper quoted later in the text, or a name inside its arguments, does not."""
    stripped = text.strip() if isinstance(text, str) else ""
    return stripped.startswith(WRAPPER_START) and leading_command_name(stripped) == SKIP_COMMAND


def user_texts(content):
    """The texts of a user message: the string, or each text block."""
    if isinstance(content, str):
        return [content]
    blocks = [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []
    return [block.get("text") for block in blocks if block.get("type") == "text"]


def skip_signals(content):
    return [core.Signal("skip", None)] if any(is_skip_command(text) for text in user_texts(content)) else []


def user_entry_signals(item, content):
    """A skip command counts even in an entry that the prompts leave out (a flagged one), which then gives no other
    signal."""
    if any(item.get(flag) for flag in NOT_PROMPT_FLAGS):
        return skip_signals(content)
    return skip_signals(content) + user_signals(content)


def entry_signals(item):
    """The signals of one transcript object: none unless its message is an object of an assistant or user entry."""
    message = item.get("message")
    if not isinstance(message, dict):
        return ()
    if item.get("type") == "assistant":
        return tuple(assistant_signals(message.get("content")))
    if item.get("type") == "user":
        return tuple(user_entry_signals(item, message.get("content")))
    return ()


class ClaudeHarness(core.Harness):
    """Claude Code: transcripts under $CLAUDE_HOME/projects, `claude -p` as the headless model."""

    name = "claude"

    def transcripts(self) -> List[core.Transcript]:
        """The regular *.jsonl files directly inside each real project directory, sorted; scratch ones included."""
        found = []
        for project in core.subdirectories(os.path.join(claude_home(), "projects"), ANY_NAME):
            found.extend(self.transcript(path) for path in core.regular_files(project, TRANSCRIPT_NAME))
        return found

    def transcript(self, path: str) -> core.Transcript:
        return core.Transcript(
            path, os.path.basename(path).rsplit(".", 1)[0], os.path.basename(os.path.dirname(os.path.abspath(path))))

    def is_scratch(self, transcript: core.Transcript) -> bool:
        return is_scratch_project(transcript.project)

    def entries(self, stream: BinaryIO) -> Iterator[core.Entry]:
        """One entry for each main-conversation object of the stream; sidechain entries never count."""
        for item in read_objects(stream):
            if item.get("isSidechain"):
                continue
            stamp = item.get("timestamp")
            yield core.Entry(
                stamp if isinstance(stamp, str) else None, non_empty_text(item.get("cwd")),
                non_empty_text(item.get("gitBranch")), entry_signals(item))

    def model_run(self) -> core.ModelRun:
        return core.ModelRun([claude_binary()] + MODEL_ARGUMENTS, MODEL_TIMEOUT_SECONDS)

    def neutralize(self, text: str) -> str:
        """The text with every ASCII "@" replaced by AT_SIGN_STAND_IN, one for one, and nothing else changed.

        Why: the model program (`claude -p`) treats an `@path` token in its input as a file reference and opens the
        named path at once, even when the file does not exist. Prompts in the digest contain such mentions.
        Under launchd macOS blames the open on this job's Python, which may have no consent for the folder, so a
        privacy dialog can block the job until somebody answers it (the first scheduled run hung until its timeout).
        The content of a mentioned file may also reach the model. The program's mention grammar is not documented,
        so every "@" is replaced, not only the path-like ones. Apply it to the model input only: the digest and
        the fallback digest keep the original text.
        """
        return text.replace("@", AT_SIGN_STAND_IN)

    def rules_override(self) -> Optional[str]:
        """The weekly-report skill directory under $CLAUDE_HOME (whether or not it exists), None when it is unset or
        empty, so that the default ~/.claude is never consulted for rules."""
        if not os.environ.get("CLAUDE_HOME"):
            return None
        return os.path.join(claude_home(), "skills", core.SKILL_NAME)
