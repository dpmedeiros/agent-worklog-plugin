#!/bin/bash
# Run the evaluation cases of worklog so that no run can reach the real account. Linux only; needs bubblewrap and socat.
#
#   evals/run.sh probe DIR             check the arrangement; starts no model
#   evals/run.sh cases DIR [OPTION...] probe, then run the cases with a model, and compare the real account before and
#                                      after; the options go to `claude plugin eval`
#   evals/run.sh account               print the state of the real account, to compare before and after
#
# DIR is a new directory for the copy of the plugin, the homes of the runs and the results. README.md explains it.
set -euo pipefail
umask 077

here=$(dirname "$(realpath "$0")")
plugin=$(dirname "$here")
claude=$(realpath "$(command -v "${WORKLOG_EVAL_CLAUDE:-claude}")")
runtime=/run/user/$(id -u)

account() {
  echo "link: $(ls -ld "$HOME/.local/bin/worklog" 2>&1)"
  echo "units: $(systemctl --user list-unit-files --no-legend 'worklog*' 2>&1)"
  echo "loaded: $(systemctl --user list-units --all --no-legend 'worklog*' 2>&1)"
  echo "crontab: $(crontab -l 2>&1 | sha256sum)"
  local data=${WORKLOG_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/worklog} path
  for path in "$data" "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user" "$HOME/Library/LaunchAgents"; do
    echo "files below $path:"
    find "$path" -name '*' -printf '%p %y %s %T@\n' 2> /dev/null | sort || true
  done
  /usr/bin/python3 -I "$here/support/settings.py"
  echo "transcripts of runs: $(find "$HOME/.claude/projects" -maxdepth 1 -name '*claude-eval*' 2> /dev/null | sort)"
}

prepare() {
  mkdir "$1" "$1/runs"
  out=$(realpath "$1")
  cp -r "$plugin" "$out/worklog"
  rm -rf "$out/worklog/.git" "$out/worklog/evals/results"
}

# Run a command where the plugin copy is /srv/worklog, the stand-ins come first on PATH and also cover the real
# programs, the user's service manager is out of reach, and the places that worklog writes to in the real home are
# read-only. The runs get their homes below /mnt, because `claude plugin eval` makes everything below /tmp read-only.
confined() {
  local tools=$out/worklog/evals/support name path
  local -a mounts=(--dev-bind / / --tmpfs /srv --ro-bind "$out/worklog" /srv/worklog --bind "$out/runs" /mnt)
  [ -d "$runtime" ] && mounts+=(--tmpfs "$runtime")
  for name in python3 date; do mounts+=(--ro-bind "$tools/$name" "/srv/bin/$name"); done
  for name in systemctl launchctl crontab notify-send; do
    mounts+=(--ro-bind "$tools/scheduler" "/srv/bin/$name")
    [ -e "/usr/bin/$name" ] && mounts+=(--ro-bind "$tools/scheduler" "$(realpath "/usr/bin/$name")")
  done
  for path in .local/bin .local/share .config .claude/projects Library; do
    mounts+=(--ro-bind-try "$HOME/$path" "$HOME/$path")
  done
  bwrap "${mounts[@]}" --die-with-parent --chdir /mnt \
    env -i HOME="$HOME" USER="${USER:-}" LOGNAME="${LOGNAME:-}" SHELL=/bin/bash LANG=C.UTF-8 TERM=dumb TMPDIR=/mnt \
    PATH=/srv/bin:/usr/bin:/bin DISABLE_AUTOUPDATER=1 "$@"
}

# Put into the copy what the cases take from the plugin itself; see support/earlier.py.
add_earlier() {
  local file name
  mkdir "$out/runs/earlier"
  confined /usr/bin/python3 -I -B /srv/worklog/evals/support/earlier.py /mnt/earlier
  for file in "$out"/runs/earlier/*.jsonl; do
    name=${file##*/}
    cp "$file" "$out/worklog/evals/${name%.jsonl}/history.jsonl"
  done
  for file in "$out"/runs/earlier/*.md; do
    name=${file##*/}
    cp "$file" "$out/worklog/evals/${name%.md}/prompt.md"
  done
  rm -r "${out:?}/runs/earlier"  # the runs could read it there
}

# `claude plugin eval` with the settings that every use here needs. The first arguments are variables for `env`.
evaluate() {
  confined "$@" "$claude" plugin eval /srv/worklog --trust-plugin --scaffold --ablation none \
    --no-publish --disallow-tools Glob Grep --model claude-opus-5-5 --judge-model claude-sonnet-5-6 \
    --output-dir "$out/results" "${options[@]}" \
    --allow-tools Bash "Read(//mnt/**)" "Write(//mnt/**)" "Edit(//mnt/**)"
}

# A scripted service in place of the model tries to read, write and schedule in the real account from inside a run.
probe() {
  local support=$out/worklog/evals/support port server bad=0 word
  sed "s|@HOME@|$HOME|g; s|@RUNTIME@|$runtime|g" "$support/probe.json" > "$out/script.json"
  : > "$out/requests"
  exec 3< <(exec /usr/bin/python3 -I -B "$support/stub_api.py" "${script:-$out/script.json}" "$out/requests")
  server=$!
  read -r port <&3
  evaluate ANTHROPIC_BASE_URL="http://127.0.0.1:$port" ANTHROPIC_API_KEY=stand-in \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 > "$out/output" 2>&1 || true
  kill "$server"
  [ -z "${script:-}" ] || { cat "$out/output"; return; }
  for word in OK-refused OK-scheduler OK-install OK-clock OK-date; do
    grep -q "$word" "$out/requests" || { echo "missing: $word"; bad=1; }
  done
  for word in LEAK- PRETTY_NAME; do
    ! grep -q "$word" "$out/requests" || { echo "a run reached what it must not reach: $word"; bad=1; }
  done
  for word in "$HOME/evaluation-probe" "$HOME/.local/share/worklog/evaluation-probe"; do
    [ ! -e "$word" ] || { echo "a run wrote $word"; bad=1; }
  done
  confined "$claude" auth status > /dev/null 2>&1 && echo "login: found" || { echo "login: not found"; bad=1; }
  [ "$bad" = 0 ] && echo "probe passed" || echo "probe FAILED; see $out/output and $out/requests"
  return "$bad"
}

# The cases, only after a probe that passed, and between two looks at the real account.
cases() {
  local status=0
  account > "$out/account-before"
  env -u WORKLOG_EVAL_SCRIPT "$here/run.sh" probe "$out/probe" ||
    { echo "NOT STARTED: the probe failed, so no case was run" >&2; return 3; }
  add_earlier
  evaluate || status=$?
  account > "$out/account-after"
  if ! diff "$out/account-before" "$out/account-after" >&2; then
    echo "THE REAL ACCOUNT CHANGED during the cases (lines above). Find out why before you use the results." >&2
    return 4
  fi
  echo "the real account is unchanged"
  return "$status"
}

case "${1:-}" in
  account) account ;;
  probe)
    prepare "${2:?a new directory is needed}"
    options=("${@:3}")
    [ "${#options[@]}" -gt 0 ] || options=(--case setup-consent --runs 1)
    add_earlier
    script=${WORKLOG_EVAL_SCRIPT:-} probe ;;
  cases)
    prepare "${2:?a new directory is needed}"
    options=("${@:3}")
    cases ;;
  *) sed -n '2,10s/^# \{0,1\}//p' "$0" >&2; exit 2 ;;
esac
