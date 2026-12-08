#!/bin/sh
# Smoke demo for reading-da62e8d4: this skill ships no public example result.json, so this only proves the entry
# point loads and unit tests (if any) pass. Real-case results are produced by the Agent on /input.
set -u
HERE="$(cd "$(dirname "$0")/.." && pwd)"; SK="$HERE/skills"
python3 "$SK/scripts/reading_task_audit.py" --help | head -5
echo "(no unit tests in pack)"
