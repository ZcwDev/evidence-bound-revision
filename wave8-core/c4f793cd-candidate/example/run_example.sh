#!/bin/sh
# Public synthetic example in a Harbor-style layout (no model, no network).
set -eu
HERE="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(mktemp -d)"; mkdir -p "$ROOT/input" "$ROOT/app/output"
cp "$HERE/example/case-01/experiment.csv" "$HERE/example/case-01/case.json" "$ROOT/input/"
echo "== positive: 2 groups x 6 animals x 2 technical replicates =="
python3 "$HERE/scripts/generate_count_figure.py" --case "$ROOT/input/case.json" --output-dir "$ROOT/app/output"
ls "$ROOT/app/output"
echo "== negative: one animal per group -> refuse, no figure, complete result.json =="
cp "$HERE/example/case-01/sparse_negative.csv" "$ROOT/input/experiment.csv"
python3 "$HERE/scripts/generate_count_figure.py" --case "$ROOT/input/case.json" --output-dir "$ROOT/app/neg" || echo "exit=$? (3 = insufficient_evidence, as intended)"
python3 -c "import json;d=json.load(open('$ROOT/app/neg/result.json'));print('status',d['status'],'| fields',sorted(d))"
rm -rf "$ROOT"
