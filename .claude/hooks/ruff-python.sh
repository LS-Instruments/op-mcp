#!/bin/sh
# PostToolUse hook (.claude/settings.json): format and lint a Python file
# after Claude Code edits it, with the ruff rules in pyproject.toml.
#
# Reads the hook's JSON on stdin and takes tool_input.file_path. Only .py
# files inside the project are touched. Without uv it does nothing, so it
# never gets in the way of an edit. When ruff check still finds a problem
# after --fix, it prints the findings to stderr and exits 2: Claude Code
# shows them to Claude (the edit itself has already happened).

command -v uv >/dev/null 2>&1 || exit 0

file=$(uv run --no-project --quiet python -c \
  'import json, sys; print(json.load(sys.stdin).get("tool_input", {}).get("file_path", ""))' \
  2>/dev/null) || exit 0

case "$file" in
  *.py) ;;
  *) exit 0 ;;
esac
case "$file" in
  "${CLAUDE_PROJECT_DIR:-$PWD}"/*) ;;
  *) exit 0 ;;
esac
[ -f "$file" ] || exit 0

# Run from the file's directory, so uv and ruff use the checkout (or
# worktree) the file belongs to.
cd "$(dirname "$file")" || exit 0

uv run --extra dev --quiet ruff format --quiet "$file" >/dev/null 2>&1
# --unfixable F401: an import added in one edit and used in the next would
# otherwise be deleted in between; it is reported instead.
findings=$(uv run --extra dev --quiet ruff check --fix --unfixable F401 --quiet "$file" 2>&1)
status=$?
# ruff check exits 1 when problems remain; anything else (uv or ruff could
# not run) is not the edit's fault and is ignored.
if [ "$status" -eq 1 ]; then
  printf 'ruff check %s:\n%s\n' "$file" "$findings" >&2
  exit 2
fi
exit 0
