#!/bin/sh
# Public synthetic example (Harbor-style layout; no model, no network).
set -eu
HERE="$(cd "$(dirname "$0")/.." && pwd)"; ROOT="$(mktemp -d)"; mkdir -p "$ROOT/input" "$ROOT/app/output"
cp "$HERE"/example/case-01/* "$ROOT/input/"
python3 "$HERE/scripts/generate_xrd_figure.py" --input "$ROOT/input/scan.csv" --cards "$ROOT/input/reference_cards.json" \
  --case "$ROOT/input/case.json" --draft "$ROOT/input/draft_plot_broken.py" --output-dir "$ROOT/app/output" | python3 -c "import sys,json;d=json.load(sys.stdin);print({k:d[k] for k in ('status','peaks_fitted','png','rutile_fraction','defects_found')})"
ls "$ROOT/app/output"; rm -rf "$ROOT"
