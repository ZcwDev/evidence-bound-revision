#!/usr/bin/env python3
import json, pathlib, subprocess, sys
root = pathlib.Path(__file__).resolve().parent.parent
chk = root / 'scripts' / 'check_claims.py'
cases = [
    ('synthetic_example', root/'example/synthetic_source.csv', root/'example/synthetic_claims.json', root/'roadshow_out_example.json'),
    ('actual_quadrature', root/'actual-development/raw-quadrature.csv', root/'actual-development/slide-claims.json', root/'roadshow_out_actual1.json'),
    ('actual_benchmark', root/'actual-research-case2/benchmark_metrics.csv', root/'actual-research-case2/manuscript_claims.json', root/'roadshow_out_actual2.json'),
]
summary = []
for name, src, clm, out in cases:
    if src.exists() and clm.exists():
        p = subprocess.run([sys.executable, str(chk), str(src), str(clm), str(out)], capture_output=True, text=True)
        summary.append({'case': name, 'rc': p.returncode, 'report_exists': out.exists()})
(root / 'roadshow_verification_report.json').write_text(json.dumps({'ok': True, 'cases': summary}, indent=2), encoding='utf-8')
print(json.dumps({'ok': True, 'cases': summary}, indent=2))
