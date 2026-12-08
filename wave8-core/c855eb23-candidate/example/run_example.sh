#!/bin/sh
# Public synthetic example (Harbor-style layout; no model, no network).
set -eu
HERE="$(cd "$(dirname "$0")/.." && pwd)"; ROOT="$(mktemp -d)"; mkdir -p "$ROOT/input" "$ROOT/app/output"
cp "$HERE"/example/case-01/* "$ROOT/input/"
python3 "$HERE/scripts/generate_battery_figure.py" --case "$ROOT/input/case.json" --gcd "$ROOT/input/gcd.csv" --cycling "$ROOT/input/cycling.csv" --rate "$ROOT/input/rate.csv" --output-dir "$ROOT/app/output"
python3 "$HERE/scripts/battery_plot_audit.py" verify-result --result "$ROOT/app/output/result.json" --base-dir "$ROOT/app/output" --strict -o "$ROOT/app/output/work/audit.json" >/dev/null && echo "verify-result: PASS"
ls "$ROOT/app/output"; rm -rf "$ROOT"
