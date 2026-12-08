#!/bin/sh
# 3-minute demo: a student essay checked against ONE REAL open-access paper (PMC8712214),
# then five tampered check files that the audit must reject.
set -u
cd "$(dirname "$0")/.."
PY=python3; S=skills/scripts/fact_verify_audit.py; EX=example/case-real-01
echo "== citation-fact-verification v2 demo (real paper: Abraham et al. 2021, Cureus, CC BY) =="
echo "-- 1. inventory: manuscript + reference hashed --"
$PY $S inventory --root $EX --expected-refs $EX/expected_refs.json | $PY -c "import sys,json;d=json.load(sys.stdin);print('  passed',d['passed'],'| refs available',d['available_reference_count'],'| missing',d['missing_reference_count'])"
echo "-- 2. verify-checks (strict): 9 atomic sub-claims against the real text --"
$PY $S verify-checks --checks $EX/checks.json --root $EX --strict --output /tmp/cbe96-demo-chk.json >/dev/null; echo "  exit=$?"
$PY -c "import json;d=json.load(open('/tmp/cbe96-demo-chk.json'));print('  verdicts',d['verdict_counts']);print('  errors',d['error_count'],'warnings',d['warning_count'])"
echo "-- 3. verify-result (strict) --"
$PY $S verify-result --result $EX/result.json --root $EX --strict >/dev/null; echo "  exit=$?"
echo "-- 4. tamper tests: each must exit 2 --"
$PY - <<'PY'
import json, subprocess, copy, tempfile, os, sys, shutil
EX='example/case-real-01'; S='skills/scripts/fact_verify_audit.py'
base=json.load(open(f'{EX}/checks.json'))
def run(d):
    t=tempfile.mkdtemp(); shutil.copytree(EX,t,dirs_exist_ok=True); json.dump(d,open(f'{t}/checks.json','w'),ensure_ascii=False)
    p=subprocess.run([sys.executable,S,'verify-checks','--checks',f'{t}/checks.json','--root',t,'--output',f'{t}/o.json','--strict'],capture_output=True,text=True)
    o=json.load(open(f'{t}/o.json')); return p.returncode, sorted({str(e)[:48] for c in o['checks'] for e in c['errors']})
T=[]
t=copy.deepcopy(base); t['checks'][1]['sub_claims'][0]['source_quote']=t['checks'][1]['sub_claims'][0]['source_quote'].replace('68.12','68.21'); T.append(('source quote 68.12->68.21',*run(t)))
t=copy.deepcopy(base); t['checks'][0]['manuscript_quote']=t['checks'][0]['manuscript_quote'].replace('118','119'); T.append(('manuscript quote 118->119',*run(t)))
t=copy.deepcopy(base); t['checks'][2]['sub_claims'][0]['verdict']='supported'; t['checks'][2]['sub_claims'][0]['distortion_type']=None; t['checks'][2]['verdict']='supported'; T.append(('27.92 relabelled supported',*run(t)))
t=copy.deepcopy(base); t['checks'][5]['source_file']='references/ref_nonexistent.txt'; t['checks'][5]['sub_claims'][0]['source_quote']='Six-month follow-up showed persistent gains.'; T.append(('invented source for absent claim',*run(t)))
t=copy.deepcopy(base); t['checks'][3]['sub_claims'][0]['source_locator']['file_line']=5; T.append(('wrong source line number',*run(t)))
for n,rc,c in T: print(f'  {n:34s} exit={rc} {c}')
PY
