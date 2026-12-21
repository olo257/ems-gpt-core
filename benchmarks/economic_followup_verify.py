"""Research gate: fail on missing artifacts, parity or planner audit errors.
MILP time limits and lower-bound gaps remain explicit rather than treated as success."""
import json,sys
from pathlib import Path
from collections import Counter
p=Path(sys.argv[1])
x=[r for f in p.glob('x86-*.json') for r in json.loads(f.read_text())]
a=json.loads((p/'arm64.json').read_text()) if (p/'arm64.json').exists() else []
idx={r['case']:r for r in x}
bad=[r['case'] for r in x+a if 'error'in r or r.get('ems_audit',{}).get('errors') or 'dispatch_sha256' not in r]
parity=[r['case'] for r in a if idx.get(r['case'],{}).get('dispatch_sha256')!=r.get('dispatch_sha256') or 'dispatch_sha256' not in r]
valid_joint=[max([0.]+[t['saving'] for t in r.get('joint_trials',[]) if t.get('valid')]) for r in x]
summary=dict(x86_count=len(x),arm64_count=len(a),unique_x86=len(idx),planner_errors=bad,parity_errors=parity,
             milp_status=dict(Counter(str(r.get('milp',{}).get('status')) for r in x)),
             conditional_equal=sum(r.get('conditional_equal',False) for r in x),
             milp_independent_audit_errors=[r['case'] for r in x if r.get('milp_audit',{}).get('errors')],
             joint_improvements=sum(v>.001 for v in valid_joint),joint_synthetic_total_pln=sum(valid_joint))
(p/'summary.json').write_text(json.dumps(summary,indent=2))
print(json.dumps(summary,indent=2))
if len(x)!=576 or len(idx)!=576 or len(a)!=24 or len(set(r['case'] for r in a))!=24 or bad or parity:
    sys.exit('Incomplete research run, planner audit failure or native parity failure')
