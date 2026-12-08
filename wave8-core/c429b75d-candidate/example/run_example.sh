#!/bin/sh
# Public synthetic example (Harbor-style layout; no model, no network).
set -eu
HERE="$(cd "$(dirname "$0")/.." && pwd)"; ROOT="$(mktemp -d)"; mkdir -p "$ROOT/input" "$ROOT/app/output"
cp "$HERE"/example/case-01/* "$ROOT/input/"
python3 "$HERE/scripts/generate_digitized_curve.py" --case "$ROOT/input/case.json" --output-dir "$ROOT/app/output" >/dev/null
python3 "$HERE/scripts/digitize_audit.py" verify-calibration --calibration "$ROOT/app/output/calibration.json" --strict -o "$ROOT/a.json" >/dev/null && echo "PASS verify-calibration"
python3 "$HERE/scripts/digitize_audit.py" verify-recovery --spec "$ROOT/app/output/redraw_spec.json" --csv "$ROOT/app/output/recovered_data.csv" --svg "$ROOT/app/output/figure_redrawn.svg" --png "$ROOT/app/output/figure_redrawn.png" --strict -o "$ROOT/b.json" >/dev/null && echo "PASS verify-recovery"
python3 "$HERE/scripts/digitize_audit.py" verify-result --result "$ROOT/app/output/result.json" --base-dir "$ROOT/app/output" --strict -o "$ROOT/c.json" >/dev/null && echo "PASS verify-result"
python3 -c "import json;d=json.load(open('$ROOT/app/output/result.json'));print('rows',d['recovered_data']['rows'],'measured',d['recovered_data']['measured_rows'],'occluded',d['recovered_data']['occluded_rows'],'| calib resid px',d['calibration']['max_calibration_residual_px'])"
rm -rf "$ROOT"
