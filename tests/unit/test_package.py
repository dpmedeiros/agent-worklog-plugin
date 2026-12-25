"""The files that make the repository a plugin (manifests, license, command, skills), links, and forbidden content.

Each check is a function that takes a plugin directory and returns its problems, one line each with the file and the
line or key. `RepositoryTest` runs them on the repository. `ChecksTest` runs them on a small valid package and on copies
with one mistake each. These checks show that text is present, not that an agent follows it.
"""

import hashlib
import json
import os
import re
import sys
import unittest
from urllib.parse import unquote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract_kit as kit  # noqa: E402

ROOT_MANIFEST = "plugin.json"
CLAUDE_MANIFEST = ".claude-plugin/plugin.json"
SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
FIXED_FIELDS = {"name": "worklog", "author": {"name": "worklog contributors"}, "license": "Apache-2.0"}
SHARED_FIELDS = ("name", "version", "description", "author", "license")
PROGRAM = "scripts/worklog"
MAX_DESCRIPTION = 1024  # characters, for a skill
SKIP_COMMAND = "commands/skip.md"
SKIP_REPLY = (
    "Worklog will leave this conversation out of every report from now on. Reports already written are unchanged. "
    "A new conversation is reported again, also one started with /clear or forked after /compact."
)
APACHE_2_SHA256 = "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"  # the text with no name filled in
SETUP_SKILL = "skills/worklog-setup/SKILL.md"
REPORT_SKILL = "skills/weekly-report/SKILL.md"
REPORT_REFERENCES = "skills/weekly-report/references"
REFERENCES = ["writing-rules.md"]  # the job puts every file of that directory into its prompt
README_LINKS = ("PRIVACY.md", SETUP_SKILL)
SKILL_PROGRAM = '"${CLAUDE_SKILL_DIR}/../../scripts/worklog"'

FENCED_BLOCK = re.compile(r"^ *(```|~~~).*?^ *\1", re.MULTILINE | re.DOTALL)
CODE_SPAN = re.compile(r"`[^`\n]*`")
LINK_TARGET = re.compile(r"\]\(\s*(<[^>\n]*>|[^)\s]+)|^ {0,3}\[[^\]\n]+\]:\s*(\S+)", re.MULTILINE)
SKILL_DIR_PATH = re.compile(r"\$\{CLAUDE_SKILL_DIR\}(/[^\s\"'`<>()|;&,]*)")
INSTALL_COMMAND = re.compile(r"(?:`|worklog\"?\s+)install\b")

HOME_PATH = re.compile(r"/(?:Users|home)/([\w.-]+)")
EMAIL = re.compile(r"[\w.%+-]+@((?:[A-Za-z0-9-]+\.)+[A-Za-z][A-Za-z0-9-]*)")
RESERVED_DOMAIN = re.compile(r"(?:.*\.)?(?:example\.(?:com|net|org)|example|test|invalid)", re.IGNORECASE)
BELOW_HOME = re.compile(r"(?:~|\$HOME|\$\{HOME\})/[\w./-]*")
CODE_BELOW_HOME = ("~/.claude", "~/.local/share/worklog", "~/.local/bin/worklog")  # all that the code may name

# What the documents said about the hook, the stored records, the cleanup and `--week`, all of it gone. A space
# in a pattern stands for any white space, because the texts are wrapped.
REMOVED_USE = (
    r"--(?:week|catch-up|since|dry-run|if-due|keep-weeks|draft)\b",
    r"\bworklog\"? (?:record|extract|sweep|window|cleanup)\b", r"`(?:record|extract|sweep|window|cleanup)\b[^`\n]*`",
)
RETIRED_EVERYWHERE = REMOVED_USE + (
    r"\bSessionEnd\b", r"\bWORKLOG_SKIP\b", r"\bstate\.json\b",
    r"\bsessions/", r"(?:\bthe|'s) hook\b", r"\ba hook stores\b", r"\brecording (?:starts|goes on)\b", r"\bcleanup\b",
    r"\bsweeps?\b", r"\bold records\b", r"\brecorded data\b", r"\blast closed week\b",
)
SHORT_NAME = r"(?<![\w:./-])/skip\b"  # another plugin's command or the user's own
RETIRED = {
    "PRIVACY.md": RETIRED_EVERYWHERE + (
        SHORT_NAME,
        r"\bkeeps a short summary\b", r"\bweek's summaries\b", r"\bis recorded like any other\b", r"\ba record holds\b",
        r"\bstored again for each week\b", r"\bdeleted session\b", r"\brecords (?:new transcripts|every transcript)\b",
        r"\btime of recording\b", r"\brecording uses\b", r"\bin one week\b", r"\bwhat worklog records\b",
        r"\btakes nothing from it\b", r"\bran in a temporary directory\b",
        r"\bdirectories that worklog creates are readable only by you\b"),
    "README.md": RETIRED_EVERYWHERE + (SHORT_NAME, r"\bkeeps a short record\b", r"\bthe sessions of one week\b",
                                       r"\bdraft or final report\b",
                                       r"\btranscript later goes into the next report\b"),
    SETUP_SKILL: RETIRED_EVERYWHERE + (r"\bwhat worklog records\b",),
}
STEP_2 = r"\n2\.(?:(?!\n3\.)[\s\S])*"  # the step of the setup skill that says what `install` writes
# What takes the place of those sentences, in the few words that must stand there.
STATED = {
    "PRIVACY.md": (r"\bwhat worklog reads, sends and keeps\b", r"/worklog:skip\b", r"\b14(?:-| )days?\b",
                   r"\bworklog deletes nothing\b", r"\bworklog\.log\b", r"/tmp-\w+",
                   r"\bforked after `?/compact\b",
                   r"/worklog:skip\b[^.]*\bfork\b|\bfork\b[^.]*/worklog:skip\b"),  # in one sentence
    "README.md": (r"\bin no weekly report\b", r"/worklog:skip\b", r"\b14(?:-| )days?\b", r"--from\b", r"--to\b"),
    SETUP_SKILL: (r"/worklog:skip\b", r"\b14(?:-| )days?\b", r"\bnothing is read\b", r"\breports stay\b",
                  STEP_2 + r"\blink\b", STEP_2 + r"\bdefinition\b"),
    REPORT_SKILL: (r"\blast_week\b", r"\bfirst_line\b"),
}


# ---- reading --------------------------------------------------------------------------------------------------------

def text_of(root, name):
    """The text of a file, "" when it is missing. A symlink is read as the path it holds."""
    path = os.path.join(root, name)
    if os.path.islink(path):
        return os.readlink(path)
    if not os.path.isfile(path):
        return ""
    with open(path, "rb") as stream:
        return stream.read().decode("utf-8", "replace")


def json_of(root, name):
    """(value, problems)"""
    if not os.path.isfile(os.path.join(root, name)):
        return None, [f"{name}: missing"]
    try:
        return json.loads(text_of(root, name)), []
    except ValueError as error:
        return None, [f"{name}: not JSON: {error}"]


def all_files(root):
    """Every file and symlink below root as a relative path, without .git."""
    names = []
    for directory, subdirectories, files in os.walk(root):
        links = [name for name in subdirectories if os.path.islink(os.path.join(directory, name))]
        subdirectories[:] = [name for name in subdirectories if name != ".git"]
        names += [os.path.relpath(os.path.join(directory, name), root) for name in files + links if name != ".git"]
    return sorted(names)


def line_at(text, offset):
    return text.count("\n", 0, offset) + 1


def blanked(pattern, text):
    """The text with every match replaced by spaces, so that offsets and line numbers stay."""
    return pattern.sub(lambda match: re.sub(r"[^\n]", " ", match.group()), text)


def differences(place, expected, actual):
    """Where two JSON values differ, each as `place.key: ...`."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        found = []
        for key in sorted(set(expected) | set(actual)):
            if key not in actual:
                found.append(f"{place}.{key}: missing, expected {expected[key]!r}")
            elif key not in expected:
                found.append(f"{place}.{key}: not expected")
            else:
                found += differences(f"{place}.{key}", expected[key], actual[key])
        return found
    if isinstance(expected, list) and isinstance(actual, list) and len(expected) == len(actual):
        return [line for index, pair in enumerate(zip(expected, actual))
                for line in differences(f"{place}[{index}]", *pair)]
    return [] if expected == actual else [f"{place}: {actual!r}, expected {expected!r}"]


# ---- the checks -----------------------------------------------------------------------------------------------------

def manifest_problems(root):
    manifests, problems = {}, []
    for name in (ROOT_MANIFEST, CLAUDE_MANIFEST):
        value, found = json_of(root, name)
        problems += found
        if not found and not isinstance(value, dict):
            problems.append(f"{name}: not an object")
        elif not found:
            manifests[name] = value
            problems += field_problems(name, value)
    if ROOT_MANIFEST in manifests:
        problems += extension_problems(manifests[ROOT_MANIFEST])
    if len(manifests) == 2:
        first, second = ({key: value.get(key) for key in SHARED_FIELDS} for value in manifests.values())
        problems += differences(f"{CLAUDE_MANIFEST} against {ROOT_MANIFEST}", first, second)
    return problems


def field_problems(name, manifest):
    problems = differences(name, FIXED_FIELDS, {key: manifest[key] for key in FIXED_FIELDS if key in manifest})
    if "hooks" in manifest:
        problems.append(f"{name}.hooks: not expected")
    version, description = manifest.get("version"), manifest.get("description")
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        problems.append(f"{name}.version: {version!r} is not x.y.z")
    if not isinstance(description, str) or not description.strip():
        problems.append(f"{name}.description: missing or empty")
    elif "codex" in description.lower():
        problems.append(f"{name}.description: claims more than Claude Code")
    return problems


def extension_problems(manifest):
    problems = []
    if manifest.get("$schema") != SCHEMA:
        problems.append(f"{ROOT_MANIFEST}.$schema: {manifest.get('$schema')!r}, expected {SCHEMA!r}")
    extensions = manifest.get("extensions")
    openai = extensions.get("com.openai") if isinstance(extensions, dict) else None
    openai = openai if isinstance(openai, dict) else {}
    place = f"{ROOT_MANIFEST}.extensions.com.openai"
    if "hooks" in openai:
        problems.append(f"{place}.hooks: not expected")
    interface = openai.get("interface")
    interface = interface if isinstance(interface, dict) else {}
    problems += [f"{place}.interface.{key}: missing or empty" for key in ("displayName", "shortDescription")
                 if not isinstance(interface.get(key), str) or not interface[key].strip()]
    if interface.get("category") != "Productivity":
        problems.append(f"{place}.interface.category: {interface.get('category')!r}, expected 'Productivity'")
    return problems


def license_problems(root):
    digest = hashlib.sha256(text_of(root, "LICENSE").encode("utf-8")).hexdigest()
    return [] if digest == APACHE_2_SHA256 else ["LICENSE: missing, or not the unchanged Apache-2.0 text"]


def hook_problems(root):
    """A file that Claude Code would load as hooks. `hooks` as a directory counts even when it is empty."""
    return ["hooks: not expected"] if os.path.lexists(os.path.join(root, "hooks")) else []


def bin_problems(root):
    """claude.ai and Cowork refuse a plugin with a `bin` directory at the top, so a marketplace would not list it."""
    return ["bin: not expected"] if os.path.lexists(os.path.join(root, "bin")) else []


def command_problems(root):
    fields, body = split_skill(text_of(root, SKIP_COMMAND))
    if fields is None:
        return [f"{SKIP_COMMAND}: missing, or no frontmatter"]
    problems = description_problems(SKIP_COMMAND, fields)
    line, value = fields.get("disable-model-invocation", (1, ""))
    if value != "true":
        problems.append(f"{SKIP_COMMAND}:{line}: disable-model-invocation {value!r}, expected 'true'")
    if not " ".join(body.split()).endswith(SKIP_REPLY):
        problems.append(f"{SKIP_COMMAND}: does not end with the reply {SKIP_REPLY!r}")
    return problems


def wording(pattern):
    """The pattern with each space matching any white space, in any letter case."""
    return re.compile(pattern.replace(" ", r"\s+"), re.IGNORECASE)


def retired_problems(root):
    """The documents are searched for all retired wording, every other shipped file for the removed command line."""
    problems = []
    for name in (name for name in all_files(root) if not name.startswith("tests" + os.sep)):
        text, patterns = text_of(root, name), RETIRED.get(name, REMOVED_USE)
        hits = {(line_at(text, match.start()), " ".join(match.group().split()))
                for pattern in patterns for match in wording(pattern).finditer(text)}
        problems += [f"{name}:{line}: retired wording {found!r}" for line, found in sorted(hits)]
    return problems


def stated_problems(root):
    return [f"{name}: nothing matches {pattern!r}" for name, patterns in STATED.items() for pattern in patterns
            if wording(pattern).search(text_of(root, name)) is None]


def split_skill(text):
    """({key: (line, value)}, body) of a SKILL.md; the first is None without a closed frontmatter block.

    It reads the YAML that skills use: one `key: value` a line, with indented lines that continue the value."""
    match = re.match(r"---\n(.*?\n)---(?:\n|$)", text, re.DOTALL)
    if match is None:
        return None, text
    fields, key = {}, None
    for number, line in enumerate(match.group(1).splitlines(), 2):
        pair = re.match(r"([\w-]+):(?:\s+(.*))?$", line)
        if pair:
            key = pair.group(1)
            fields[key] = (number, (pair.group(2) or "").strip())
        elif key and line.startswith((" ", "\t")):
            fields[key] = (fields[key][0], f"{fields[key][1]} {line.strip()}".strip())
    return fields, text[match.end():]


def skill_problems(root):
    directory = os.path.join(root, "skills")
    names = sorted(name for name in (os.listdir(directory) if os.path.isdir(directory) else ())
                   if os.path.isdir(os.path.join(directory, name)))
    problems = [f"{path}: missing" for path in (SETUP_SKILL, REPORT_SKILL) if path.split("/")[1] not in names]
    for name in names:
        path = f"skills/{name}/SKILL.md"
        problems += frontmatter_problems(name, path, root)
        if SKILL_PROGRAM not in split_skill(text_of(root, path))[1]:
            problems.append(f"{path}: does not call {SKILL_PROGRAM}")
    directory = os.path.join(root, REPORT_REFERENCES)
    found = sorted(os.listdir(directory)) if os.path.isdir(directory) else []
    return problems + ([] if found == REFERENCES else [f"{REPORT_REFERENCES}: holds {found}, expected {REFERENCES}"])


def frontmatter_problems(directory, path, root):
    fields, _body = split_skill(text_of(root, path))
    if fields is None:
        return [f"{path}: missing, or no frontmatter"]
    problems = []
    line, name = fields.get("name", (1, ""))
    if name.strip("\"'") != directory:
        problems.append(f"{path}:{line}: name {name!r} is not the directory {directory!r}")
    line, description = fields.get("description", (1, ""))
    length = len(re.sub(r"^([\"'])(.*)\1$", r"\2", description))
    if length > MAX_DESCRIPTION:
        problems.append(f"{path}:{line}: description has {length} characters, more than {MAX_DESCRIPTION}")
    return problems + description_problems(path, fields)


def description_problems(path, fields):
    problems = []
    line, description = fields.get("description", (1, ""))
    if not re.sub(r"^[>|][+-]?|[\"']", "", description).strip():
        problems.append(f"{path}:{line}: description missing or empty")
    elif description[0] not in "\"'>|" and re.search(r":\s|\s#", description):
        problems.append(f"{path}:{line}: description needs quotes: YAML reads `: ` and ` #` in it as syntax")
    return problems


def setup_order_problems(root):
    text = text_of(root, SETUP_SKILL)
    _fields, body = split_skill(text)
    start = len(text) - len(body)
    install, privacy = INSTALL_COMMAND.search(body), body.find("PRIVACY.md")
    problems = []
    if install is None:
        problems.append(f"{SETUP_SKILL}: does not name the command `install`")
    elif not 0 <= privacy < install.start():
        line = line_at(text, start + install.start())
        problems.append(f"{SETUP_SKILL}:{line}: names `install` before PRIVACY.md")
    return problems


def link_targets(text):
    """(line, target) of each relative link outside code, without its fragment and decoded."""
    prose = blanked(CODE_SPAN, blanked(FENCED_BLOCK, text))
    for match in LINK_TARGET.finditer(prose):
        target = (match.group(1) or match.group(2)).strip("<>")
        path = unquote(target.partition("#")[0])
        if path and not re.match(r"[A-Za-z][A-Za-z0-9+.-]*:|//", target):
            yield line_at(text, match.start()), path


def leads_nowhere(root, start, path):
    """True unless `path`, read from the directory `start`, is something inside the plugin."""
    full = os.path.normpath(os.path.join(root, start, path))
    return not (os.path.exists(full) and os.path.commonpath([os.path.normpath(root), full]) == os.path.normpath(root))


def link_problems(root):
    problems = []
    for name in (name for name in all_files(root) if name.endswith(".md")):
        text, parts = text_of(root, name), name.split(os.sep)
        for line, path in link_targets(text):
            if leads_nowhere(root, os.path.dirname(name), path):
                problems.append(f"{name}:{line}: link to {path} leads nowhere")
        skill = os.path.join(*parts[:2]) if parts[0] == "skills" and len(parts) > 2 else None
        for match in SKILL_DIR_PATH.finditer(text):
            path = match.group(1).strip("/").rstrip(".:")
            if skill is None or leads_nowhere(root, skill, path):
                problems.append(f"{name}:{line_at(text, match.start())}: {match.group()} leads nowhere")
    return problems


def readme_problems(root):
    targets = {os.path.normpath(path) for _line, path in link_targets(text_of(root, "README.md"))}
    problems = [f"{name}: missing" for name in ("README.md", "PRIVACY.md")
                if not os.path.isfile(os.path.join(root, name))]
    return problems + [f"README.md: no link to {name}" for name in README_LINKS if name not in targets]


def content_problems(root):
    problems = []
    for name in all_files(root):
        for number, line in enumerate(text_of(root, name).split("\n"), 1):
            hits = [f"home path {match.group()}" for match in HOME_PATH.finditer(line)]
            hits += [f"email address {match.group()}" for match in EMAIL.finditer(line)
                     if not RESERVED_DOMAIN.fullmatch(match.group(1))]
            problems += [f"{name}:{number}: {hit}" for hit in hits]
    return problems


def code_path_problems(root):
    """Paths below the home directory in the code. There is no default model program, so none may be named there."""
    return [f"{name}:{number}: path below home {match.group()}"
            for name in all_files(root) if name.startswith(("scripts" + os.sep, "lib" + os.sep))
            for number, line in enumerate(text_of(root, name).split("\n"), 1)
            for match in BELOW_HOME.finditer(line) if match.group().rstrip("./") not in CODE_BELOW_HOME]


# ---- the tests ------------------------------------------------------------------------------------------------------

class RepositoryTest(unittest.TestCase):
    def assert_none(self, problems):
        if problems:
            self.fail("\n" + "\n".join(problems))

    def test_the_manifests_are_valid_and_agree(self):
        self.assert_none(manifest_problems(kit.REPO_ROOT))

    def test_the_license_is_the_unchanged_apache_text(self):
        self.assert_none(license_problems(kit.REPO_ROOT))

    def test_the_package_has_no_hook(self):
        self.assert_none(hook_problems(kit.REPO_ROOT))

    def test_the_package_has_no_bin_directory_at_the_top(self):
        self.assert_none(bin_problems(kit.REPO_ROOT))

    def test_the_skip_command_is_only_for_the_user_and_asks_for_the_fixed_reply(self):
        self.assert_none(command_problems(kit.REPO_ROOT))

    def test_the_documents_say_nothing_about_the_hook_the_records_or_the_removed_options(self):
        self.assert_none(retired_problems(kit.REPO_ROOT))

    def test_the_documents_state_the_skip_command_the_14_days_and_what_stays(self):
        self.assert_none(stated_problems(kit.REPO_ROOT))

    def test_every_skill_is_named_and_described_and_calls_the_program_of_its_plugin(self):
        self.assert_none(skill_problems(kit.REPO_ROOT))

    def test_the_setup_skill_names_the_privacy_text_before_install(self):
        self.assert_none(setup_order_problems(kit.REPO_ROOT))

    def test_the_readme_links_to_the_privacy_text_and_the_setup_skill(self):
        self.assert_none(readme_problems(kit.REPO_ROOT))

    def test_every_relative_link_and_skill_path_in_markdown_exists(self):
        self.assert_none(link_problems(kit.REPO_ROOT))

    def test_no_file_holds_a_home_path_or_an_email_address(self):
        self.assert_none(content_problems(kit.REPO_ROOT))

    def test_the_code_names_no_path_below_home_except_its_own_and_that_of_claude_code(self):
        self.assert_none(code_path_problems(kit.REPO_ROOT))


class PluginNameTest(kit.ContractCase):
    def test_the_name_in_the_code_is_the_name_in_both_manifests(self):
        name = self.core_attr("PLUGIN_NAME")

        for manifest in (ROOT_MANIFEST, CLAUDE_MANIFEST):
            with self.subTest(manifest):
                self.assertEqual(json_of(kit.REPO_ROOT, manifest)[0]["name"], name)


SHARED = dict(FIXED_FIELDS, version="1.2.3", description="Reports Claude Code sessions.")
INTERFACE = {"displayName": "Worklog", "shortDescription": "Weekly notes", "category": "Productivity"}
SKILL = """---
name: worklog-setup
description: Use when setting worklog up.
---
Read `${CLAUDE_SKILL_DIR}/../../PRIVACY.md`. After a yes:

```sh
"${CLAUDE_SKILL_DIR}/../../scripts/worklog" install
```

It covers up to 14 days, without a session that ran `/worklog:skip`. After a no, nothing is read. After a removal the
reports stay.

2. It writes the link and the job's definition.
3. Ask.
"""
REPORT = "---\nname: weekly-report\ndescription: Use for a report.\n---\nRun `%s digest`.\n" \
         "Use `last_week` and `first_line`.\n" % SKILL_PROGRAM
COMMAND = "---\ndescription: Leave this out.\ndisable-model-invocation: true\n---\nReply only:\n\n%s\n" % SKIP_REPLY
README = "Read [the privacy text](PRIVACY.md#top) and [the skill](skills/worklog-setup/SKILL.md).\n" \
         "Use `--from` and `--to`, or `/worklog:skip`. Keep transcripts for 14 days.\n" \
         "Late work is in no weekly report.\n"
PRIVACY = "Mail dev@example.test or dev@mail.example.com.\nIt reads 14 days, not after `/worklog:skip`.\n" \
          "See `logs/worklog.log`. Worklog deletes\nnothing.\n" \
          "This is what worklog reads, sends and keeps, but not in `/tmp` or `/tmp-build`.\n" \
          "A conversation forked\nafter `/compact` is reported. Type `/worklog:skip` in the fork too.\n"
VALID = {
    ROOT_MANIFEST: json.dumps(dict(SHARED, **{"$schema": SCHEMA,
                                             "extensions": {"com.openai": {"interface": INTERFACE}}})),
    CLAUDE_MANIFEST: json.dumps(SHARED), PROGRAM: "# Reads ~/.claude.\n", SETUP_SKILL: SKILL, SKIP_COMMAND: COMMAND,
    REPORT_SKILL: REPORT, REPORT_REFERENCES + "/writing-rules.md": "Be brief.\n",
    "README.md": README, "PRIVACY.md": PRIVACY,
}
SETUP_PATH = "${CLAUDE_SKILL_DIR}/../../PRIVACY.md"
MISTAKES = {  # check, file, text in it, its replacement, what the problem names

    "versions differ": (manifest_problems, CLAUDE_MANIFEST, "1.2.3", "1.2.4",
                                   CLAUDE_MANIFEST + r" .*\.version: '1.2.4'"),
    "descriptions differ": (manifest_problems, CLAUDE_MANIFEST, "Reports", "Keeps", r"\.description: 'Keeps"),
    "version of two numbers": (manifest_problems, ROOT_MANIFEST, "1.2.3", "1.2", r"^plugin\.json\.version: '1\.2'"),
    "a person as author": (manifest_problems, ROOT_MANIFEST, "worklog contributors", "Some One", r"\.author\.name"),
    "hooks for Codex": (manifest_problems, ROOT_MANIFEST, '"interface"', '"hooks": "x", "interface"', r"openai\.hooks"),
    "not JSON": (manifest_problems, ROOT_MANIFEST, "{", "", r"^plugin\.json: not JSON"),
    "a hooks file in a manifest": (manifest_problems, CLAUDE_MANIFEST, '"name"', '"hooks": "./h.json", "name"',
                                   r"^\.claude-plugin/plugin\.json\.hooks: not expected"),
    "a command the model may start": (command_problems, SKIP_COMMAND, "true", "false", r"skip\.md:3: disable-model"),
    "a command without that field": (command_problems, SKIP_COMMAND, "disable-model-invocation: true\n", "",
                                     r"skip\.md:1: disable-model-invocation ''"),
    "a command without a description": (command_problems, SKIP_COMMAND, "description: Leave this out.\n", "",
                                        r"skip\.md:1: description missing"),
    "another reply": (command_problems, SKIP_COMMAND, "from now on", "from today", r"does not end with the reply"),
    "words after the reply": (command_problems, SKIP_COMMAND, "/compact.", "/compact. Bye.", r"does not end with"),
    "a skill that calls the program on PATH": (skill_problems, REPORT_SKILL, SKILL_PROGRAM, "worklog",
                                               r"^skills/weekly-report/SKILL\.md: does not call"),
    "a removed command in a skill": (retired_problems, REPORT_SKILL, "digest", "sweep --all", r"SKILL\.md:5: .*sweep"),
    "a removed option outside the documents": (retired_problems, SKIP_COMMAND, "Reply", "Pass --draft. Reply",
                                               r"^commands/skip\.md:5: .*'--draft'"),
    "a retired option": (retired_problems, "README.md", "`--from`", "`--week last`", r"^README\.md:2: .*'--week'"),
    "a retired file": (retired_problems, "PRIVACY.md", "logs/worklog.log", "state.json", r"^PRIVACY\.md:3: .*state"),
    "retired words across a line break": (retired_problems, SETUP_SKILL, "After a no", "Recording\ngoes on. After a no",
                                          r"SKILL\.md:11: .*'Recording goes on'"),
    "a step that does not name the link": (stated_problems, SETUP_SKILL, "the link and", "", r"SKILL\.md: .*link"),
    "no word about skipping": (stated_problems, "README.md", "/worklog:skip", "that", r"^README\.md: .*skip"),
    "no word about a fork after compact": (stated_problems, "PRIVACY.md", "/compact", "/clear", r"^PRIVACY.*compact"),
    "no word about skipping in the fork": (stated_problems, "PRIVACY.md", "in the fork", "there", r"^PRIVACY.*fork"),
    "the short name of the command": (retired_problems, "README.md", "/worklog:skip", "/skip",
                                  r"^README\.md:2: .*/skip"),
    "another skill name": (skill_problems, SETUP_SKILL, "name: worklog-setup", "name: setup",
                                   r"SKILL\.md:2: name 'setup'"),
    "empty description": (skill_problems, SETUP_SKILL, "Use when setting worklog up.", "", r"SKILL\.md:3: description"),
    "colon in a plain description": (skill_problems, SETUP_SKILL, "Use when", "Use: when", r"SKILL\.md:3: .*quotes"),
    "no frontmatter": (skill_problems, SETUP_SKILL, "---\nname", "name", r"no frontmatter"),
    "privacy text after install": (setup_order_problems, SETUP_SKILL, "Read `", "Run `install`. Read `",
                                   r"SKILL\.md:5: "),
    "privacy text not named": (setup_order_problems, SETUP_SKILL, "PRIVACY.md", "README.md", r"SKILL\.md:8: "),
    "no link to the skill": (readme_problems, "README.md", SETUP_SKILL, "PRIVACY.md", r"no link to skills/"),
    "broken link": (link_problems, "README.md", "PRIVACY.md#top", "PRIVATE.md", r"^README\.md:1: link to PRIVATE\.md"),
    "link out of the plugin": (link_problems, "README.md", "PRIVACY.md#top", "../", r"link to \.\./ leads nowhere"),
    "skill path one level short": (link_problems, SETUP_SKILL, SETUP_PATH, SETUP_PATH.replace("../", "", 1),
                                   r"SKILL\.md:5: .*leads nowhere"),
    "skill path in a code block": (link_problems, SETUP_SKILL, "scripts/worklog", "scripts/log",
                                   r"SKILL\.md:8: .*scripts/log"),
    "Linux home path": (content_problems, "PRIVACY.md", "Mail", "\n/" + "home/someone/x", r"md:2: home path"),
    "macOS home path": (content_problems, "PRIVACY.md", "Mail", "\n/" + "Users/someone", r"md:2: home path"),
    "email address": (content_problems, "PRIVACY.md", "example.test", "mail" + ".org", r"md:1: email address"),
    "lookalike of a reserved domain": (content_problems, "PRIVACY.md", "example.test", "myexample" + ".com",
                                   r"md:1: email"),
    "a default program below home": (code_path_problems, PROGRAM, "~/.claude", "~/.claude-demo/bin/tool",
                                     r"^scripts/worklog:1: path below home ~/\.claude-demo/bin/tool"),
    "a default program by variable": (code_path_problems, PROGRAM, "~/.claude", "$HOME/bin/tool",
                                      r"^scripts/worklog:1: path below home \$HOME/bin/tool"),
}
CHECKS = (manifest_problems, hook_problems, bin_problems, command_problems, skill_problems, setup_order_problems,
          readme_problems, link_problems, content_problems, code_path_problems, retired_problems, stated_problems)


class ChecksTest(kit.ContractCase):
    def package(self, name, files):
        root = self.make_dir(name.replace(" ", "-"))
        for path, text in files.items():
            kit.write_text(os.path.join(root, path), text)
        return root

    def test_a_valid_package_has_no_problem(self):
        root = self.package("valid", VALID)
        for check in CHECKS:
            with self.subTest(check.__name__):
                self.assertEqual(check(root), [])

    def test_each_mistake_is_reported_with_its_file_and_its_line_or_key(self):
        for name, (check, path, old, new, expected) in MISTAKES.items():
            with self.subTest(name):
                self.assertIn(old, VALID[path])
                root = self.package(name, dict(VALID, **{path: VALID[path].replace(old, new, 1)}))

                self.assertRegex("\n".join(check(root)), re.compile(expected, re.MULTILINE))

    def test_a_hooks_directory_is_reported_even_without_a_file(self):
        root = self.package("hooks", VALID)
        os.mkdir(os.path.join(root, "hooks"))

        self.assertEqual(hook_problems(root), ["hooks: not expected"])

    def test_a_bin_directory_is_reported_only_at_the_top(self):
        root = self.package("bin", VALID)
        os.makedirs(os.path.join(root, "lib", "bin"))
        self.assertEqual(bin_problems(root), [])
        os.mkdir(os.path.join(root, "bin"))

        self.assertEqual(bin_problems(root), ["bin: not expected"])

    def test_a_skill_description_may_have_1024_characters_and_no_more(self):
        for length, count in ((1024, 0), (1025, 1)):
            for text in ("x" * length, '"%s"' % ("x" * length)):
                with self.subTest(length=length, quoted=text[0] == '"'):
                    skill = REPORT.replace("Use for a report.", text)
                    root = self.package("length-%d-%d" % (length, len(text)), dict(VALID, **{REPORT_SKILL: skill}))

                    self.assertEqual(len(skill_problems(root)), count)

    def test_another_file_beside_the_writing_rules_is_reported(self):
        root = self.package("references", dict(VALID, **{REPORT_REFERENCES + "/notes.md": "Notes\n"}))

        self.assertRegex("\n".join(skill_problems(root)), r"references: holds \['notes\.md', 'writing-rules\.md'\]")

    def test_a_license_with_a_name_filled_in_is_reported(self):
        root = self.package("license", dict(VALID, LICENSE="Copyright 2026 Some One\n"))

        self.assertEqual(len(license_problems(root)), 1)


if __name__ == "__main__":
    unittest.main()
