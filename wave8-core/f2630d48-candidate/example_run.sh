#!/bin/sh
# Harbor-layout rehearsal (no model, no network): case.json + figure.svg -> repaired SVG/PNG + ledger + result.json
set -eu
HERE="$(cd "$(dirname "$0")/.." && pwd)"; ROOT="$(mktemp -d)"; mkdir -p "$ROOT/input" "$ROOT/app/output"
cp "$HERE"/example/case.json "$HERE"/example/figure.svg "$ROOT/input/"
python3 "$HERE/skills/scripts/svg_text_repair.py" harbor --case "$ROOT/input/case.json" --output-dir "$ROOT/app/output"
python3 "$HERE/skills/scripts/text_repair_audit.py" verify-repairs --help >/dev/null 2>&1 || true
ls "$ROOT/app/output"; rm -rf "$ROOT"
