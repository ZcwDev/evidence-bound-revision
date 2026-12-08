#!/bin/sh
# 3-minute demo: clean -> selfcheck passes -> six injected defects -> selfcheck catches each.
set -u
cd "$(dirname "$0")/.."
PY=python3; S=scripts/clean_table.py; EX=example/case-01; W=$(mktemp -d)
echo "== scientific-data-cleaning v2 demo (public example, not a formal case) =="
python3 --version
echo "-- 1. clean --"
t0=$(date +%s); $PY $S clean --raw $EX/raw.csv --dictionary $EX/dictionary.json --workorder $EX/workorder.md --out $W/out; rc=$?
echo "exit=$rc  rows: $(python3 -c "import csv;print(len(list(csv.reader(open('$W/out/cleaned.csv'))))-1)") kept  header: $(head -1 $W/out/cleaned.csv | cut -d, -f4)"
echo "-- 2. selfcheck on the clean output (must pass) --"
$PY $S selfcheck --raw $EX/raw.csv --dictionary $EX/dictionary.json --out $W/out | $PY -c "import sys,json;d=json.load(sys.stdin);print('ok' if d['ok'] else 'FAIL', {k:v for k,v in d['checks'].items()})"
echo "-- 3. inject six defects; selfcheck must catch each --"
for d in header_unit collapse_censored skip_qc date_unflagged report_mismatch drop_row; do
  $PY $S inject --out $W/out --defect $d --target $W/inj-$d >/dev/null
  $PY $S selfcheck --raw $EX/raw.csv --dictionary $EX/dictionary.json --out $W/inj-$d > $W/sc-$d.json; rc=$?
  printf '  %-18s selfcheck exit=%s  %s\n' "$d" "$rc" "$($PY -c "import json;print([e['code'] for e in json.load(open('$W/sc-$d.json'))['errors']])")"
done
echo "-- 4. determinism: second run byte-identical --"
$PY $S clean --raw $EX/raw.csv --dictionary $EX/dictionary.json --workorder $EX/workorder.md --out $W/out2 >/dev/null
for f in cleaned.csv quality_report.json change_log.jsonl; do cmp -s $W/out/$f $W/out2/$f && echo "  same $f" || echo "  DIFF $f"; done
rm -rf "$W"
