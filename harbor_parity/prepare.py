"""Prepare original PlanBench inputs directly from upstream prompt files."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import yaml

p=argparse.ArgumentParser()
p.add_argument('--output',type=Path,required=True)
p.add_argument('--split',choices=['full','parity'],default='parity')
p.add_argument('--task-ids',nargs='+')
a=p.parse_args()
root=Path(__file__).resolve().parents[1]/'plan-bench'
records=[]
for path in sorted((root/'prompts').glob('*/*.json')):
    rows=json.loads(path.read_text())['instances']
    ranked=sorted((r['instance_id'] for r in rows),key=lambda i:hashlib.sha256(f'planbench-parity-42:{path.parent.name}:{path.stem}:{i}'.encode()).hexdigest())
    selected=set(ranked[:math.ceil(len(rows)/10)])
    for row in rows:
        task_id=f"planbench-{path.parent.name}-{path.stem}-{row['instance_id']}".replace('_','-')
        if a.split=='parity' and row['instance_id'] not in selected:continue
        if a.task_ids and task_id not in a.task_ids:continue
        records.append(dict(task_id=task_id,domain=path.parent.name,category=path.stem,instance_id=row['instance_id'],
                            prompt='Save your final answer in /app/answer.txt. The verifier reads this file.\n\n'+row['query']+'\n\nSave the final answer to /app/answer.txt using the terminal before finishing. A chat response alone is not submitted; the verifier reads /app/answer.txt.\n'))
if a.task_ids and set(a.task_ids)-{r['task_id'] for r in records}:raise ValueError('Requested task IDs are absent from the chosen split')
a.output.parent.mkdir(parents=True,exist_ok=True)
a.output.write_text(json.dumps(records,indent=2)+'\n')
print(f'Prepared {len(records)} original-side inputs')
