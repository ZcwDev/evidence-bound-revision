#!/bin/sh
# Harbor-layout rehearsal (no model, no network): case.json -> diagram.svg/png + layout.json + result.json -> 3 gates.
set -eu
HERE="$(cd "$(dirname "$0")/.." && pwd)"; ROOT="$(mktemp -d)"; mkdir -p "$ROOT/input" "$ROOT/app/output"
cp "$HERE/example/case.json" "$ROOT/input/"
python3 "$HERE/skills/scripts/diagram_reflow.py" --case "$ROOT/input/case.json" --output-dir "$ROOT/app/output" >/dev/null
for g in "verify-topology --spec $ROOT/input/case.json --svg $ROOT/app/output/diagram.svg" "verify-geometry --svg $ROOT/app/output/diagram.svg --png $ROOT/app/output/diagram.png" "verify-result --result $ROOT/app/output/result.json --base-dir $ROOT/app/output"; do
  python3 "$HERE/skills/scripts/diagram_audit.py" $g --strict -o "$ROOT/g.json" >/dev/null && echo "PASS $g" || { echo "FAIL $g"; exit 1; }
done
rm -rf "$ROOT"
