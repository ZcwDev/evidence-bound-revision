#!/bin/sh
# One-command demo for reading-95061011 (no model, no network). Runs the skill's own verifier on the public
# example (must accept), then on a deliberately tampered copy (must reject).
set -u
HERE="$(cd "$(dirname "$0")/.." && pwd)"; SK="$HERE/skills"; EX="$HERE/output/result.json"; PY=python3
echo "== reading-95061011: verify public example =="
$PY "$SK/scripts/multidoc_audit.py" audit --result "$EX" --strict >/tmp/reading-95061011-ok.json 2>&1 && echo "PASS  example accepted" || { echo "FAIL  example rejected (see /tmp/reading-95061011-ok.json)"; exit 1; }
echo "== tamper test (status): verifier must reject =="
T="$(mktemp -d)"; mkdir -p "$T/ex"; cp "$(dirname "$EX")"/* "$T/ex/" 2>/dev/null
$PY - "$T/ex/result.json" status <<'PYEOF'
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
$PY "$SK/scripts/multidoc_audit.py" audit --result "$T/ex/result.json" --strict >/tmp/reading-95061011-tamper.json 2>&1 && echo "WARN  verifier accepted the tampered copy — self-check has no teeth on this example" || echo "PASS  tampered result rejected"
rm -rf "$T"
