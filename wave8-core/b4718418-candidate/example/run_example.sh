#!/bin/sh
# Harbor-layout rehearsal of the public example (no model, no network):
#   /input/case.json + /input/frames/*.png  ->  /app/output/{figure.png,figure.svg,figure.pdf,panel_spec.json,result.json}
# Run from the installed skill location; here we simulate it with the repo copy.
set -eu
HERE="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(mktemp -d)"; mkdir -p "$ROOT/app/work" "$ROOT/app/output"
cp -R "$HERE/example/case-01/." "$ROOT/input_tmp/"; mv "$ROOT/input_tmp" "$ROOT/input"
python3 "$HERE/scripts/generate_microscopy_figure.py" --case "$ROOT/input/case.json" --output-dir "$ROOT/app/output"
for g in "verify-calibration --spec $ROOT/app/output/panel_spec.json" \
         "verify-figure --spec $ROOT/app/output/panel_spec.json --svg $ROOT/app/output/figure.svg --png $ROOT/app/output/figure.png" \
         "verify-result --result $ROOT/app/output/result.json --base-dir $ROOT/app/output"; do
  python3 "$HERE/scripts/microscopy_audit.py" $g --strict -o "$ROOT/app/work/gate.json" >/dev/null && echo "PASS  $g" || { echo "FAIL  $g"; exit 1; }
done
echo "outputs:"; ls -la "$ROOT/app/output" | awk '{print "  "$5" "$9}' | tail -n +2
rm -rf "$ROOT"
