"""Print what is stable in Claude Code's own settings of the real account, for `run.sh account`: names and checksums only.

Claude Code rewrites ~/.claude.json and refreshes its plugin caches and versions all the time, so of those files only the
parts below are recorded."""

import glob
import hashlib
import json
import os

CLAUDE = os.path.expanduser("~/.claude")
OF_RUNS = ("claude-eval", "/srv/worklog", "/mnt/")


def loaded(path):
    try:
        with open(path, encoding="utf-8") as stream:
            return json.load(stream)
    except FileNotFoundError:
        return {}


def checksum(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def main():
    for path in sorted(glob.glob(os.path.join(CLAUDE, "settings*.json"))):
        with open(path, "rb") as stream:
            print(f"{path}: {hashlib.sha256(stream.read()).hexdigest()}")
    state = loaded(CLAUDE + ".json")
    for key in ("mcpServers", "customApiKeyResponses"):
        print(f"~/.claude.json {key}: {checksum(state.get(key))}")
    projects = [path for path in state.get("projects", {}) if any(word in path + "/" for word in OF_RUNS)]
    print(f"~/.claude.json projects of runs: {sorted(projects)}")
    installed = loaded(os.path.join(CLAUDE, "plugins", "installed_plugins.json")).get("plugins", {})
    print("plugins:", sorted(f"{name} {entry.get('scope')}" for name, entries in installed.items() for entry in entries))
    known = loaded(os.path.join(CLAUDE, "plugins", "known_marketplaces.json"))
    print("marketplaces:", sorted(f"{name} {checksum(entry.get('source'))}" for name, entry in known.items()))
    data = os.path.join(CLAUDE, "plugins", "data")
    print("plugin data:", sorted(os.listdir(data)) if os.path.isdir(data) else [])


if __name__ == "__main__":
    main()
