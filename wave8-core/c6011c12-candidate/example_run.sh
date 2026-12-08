#!/bin/sh
# Harbor-layout rehearsal (no model, no network): case + spec + style + data -> 12 figures (png/svg/pdf) + result.json
set -eu
HERE="$(cd "$(dirname "$0")/.." && pwd)"; ROOT="$(mktemp -d)"; mkdir -p "$ROOT/input" "$ROOT/app/output"
cp "$HERE"/example/* "$ROOT/input/"
python3 "$HERE/skills/scripts/generate_series_figure.py" --case "$ROOT/input/case.json" --spec "$ROOT/input/synthetic_figure_spec.json" --style-config "$ROOT/input/synthetic_style_config.json" --data "$ROOT/input/synthetic_series_data.csv" --output-dir "$ROOT/app/output" >/dev/null
ls "$ROOT/app/output" | wc -l | xargs echo "output files:"
python3 "$HERE/skills/scripts/graphics_audit.py" verify-series --help >/dev/null 2>&1 && echo "audit CLI present"
rm -rf "$ROOT"
