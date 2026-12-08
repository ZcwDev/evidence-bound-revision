#!/bin/sh
# One-command demo for library-c050aaed (no model, no network). Runs the skill's own verifier on the public
# example (must accept), then on a deliberately tampered copy (must reject).
set -u
HERE="$(cd "$(dirname "$0")/.." && pwd)"; SK="$HERE/skills"; EX="$HERE/skills/example/sample_result.json"; PY=python3
echo "== library-c050aaed: verify public example =="
$PY "$SK/scripts/annotation_audit.py" verify-result --result "$EX"  >/tmp/library-c050aaed-ok.json 2>&1 && echo "PASS  example accepted" || { echo "FAIL  example rejected (see /tmp/library-c050aaed-ok.json)"; exit 1; }
echo "== tamper test (case_id): verifier must reject =="
T="$(mktemp -d)"; mkdir -p "$T/ex"; cp "$(dirname "$EX")"/* "$T/ex/" 2>/dev/null
$PY - "$T/ex/sample_result.json" case_id <<'PYEOF'
import json,sys
p=sys.argv[1]; d=json.load(open(p)); V=sys.argv[2]
if V=="sha256":
    for k in ('sources','outputs','artifacts'):
        for it in d.get(k) or []:
            if isinstance(it,dict) and it.get('sha256'):
                it['sha256']='0'*64 if it['sha256']!='0'*64 else 'f'*64; break
elif V=="case_id":
    d['case_id']=''
else:
    d['sources']=[]; d['status']='completed'
json.dump(d,open(p,'w'),ensure_ascii=False,indent=1)
PYEOF
$PY "$SK/scripts/annotation_audit.py" verify-result --result "$T/ex/sample_result.json"  >/tmp/library-c050aaed-tamper.json 2>&1 && echo "WARN  verifier accepted the tampered copy — self-check has no teeth on this example" || echo "PASS  tampered result rejected"
rm -rf "$T"
echo "== real-scenario: a .docx safety rule and a GB18030 .txt note must both be readable =="
python3 "$HERE/demo/real_scenario_check.py" "$HERE/skills/scripts/annotation_audit.py" inventory --root {root} --out {out}
