"""Recompute task_2 optimal costs with the upstream A* LM-cut search."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import yaml
root = Path(sys.argv[1]).resolve() / 'plan-bench'
out = Path(sys.argv[2]).resolve()
out.mkdir(parents=True, exist_ok=True)
records = []
for path in sorted((root / 'prompts').glob('*/*optimality*.json')):
    config = yaml.safe_load((root / 'configs' / (path.parent.name+'.yaml')).read_text())
    for row in json.loads(path.read_text())['instances']:
        domain = root / 'instances' / config['domain_file']
        instance = root / 'instances' / config['instance_dir'] / config['instances_template'].format(row['instance_id'])
        key = hashlib.sha256(domain.read_bytes()+b'\0'+instance.read_bytes()).hexdigest()
        records.append(dict(domain=path.parent.name, instance_id=row['instance_id'], key=key,
                            domain_path=str(domain), instance_path=str(instance),
                            reference_cost=len(re.findall(r'\([^()]+\)',row['ground_truth_plan']))))
unique = {r['key']:r for r in records}
def solve(item):
    key, row = item
    result_path = out / (key+'.json')
    if result_path.exists():
        return json.loads(result_path.read_text())
    with tempfile.TemporaryDirectory() as tmp:
        plan = Path(tmp) / 'plan'
        process = subprocess.run(['/opt/downward/fast-downward.py','--plan-file',str(plan),
                                  row['domain_path'],row['instance_path'],'--search','astar(lmcut())'],
                                 cwd=tmp, text=True, capture_output=True, timeout=600)
        (out / (key+'.log')).write_text(process.stdout+process.stderr)
        if process.returncode != 0 or not plan.exists():
            raise RuntimeError(f'Planner failed: {key}, {process.returncode}')
        match = re.search(r'; cost = (\d+)',plan.read_text())
        cost = int(match.group(1))
        val = subprocess.run(['validate',row['domain_path'],row['instance_path'],str(plan)],text=True,capture_output=True,timeout=30)
        assert 'Plan valid' in val.stdout
        result = dict(key=key,cost=cost,validated=True)
        result_path.write_text(json.dumps(result)+'\n')
        return result
costs = {}
with ThreadPoolExecutor(max_workers=4) as pool:
    for i, result in enumerate(pool.map(solve, unique.items()),1):
        costs[result['key']] = result['cost']
        if i % 100 == 0: print(f'{i}/{len(unique)} unique instances',flush=True)
for row in records:
    row['optimal_cost'] = costs[row['key']]
    row['matches'] = row['optimal_cost'] == row['reference_cost']
summary = dict(tasks=len(records), unique_instances=len(unique), matched=sum(r['matches'] for r in records), records=records)
(out / 'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
print(json.dumps({k:v for k,v in summary.items() if k!='records'}))
