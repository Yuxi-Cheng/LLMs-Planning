"""Regenerate the inconsistent 12 records using upstream templates and pinned PDDL."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import yaml
from tarski.io import PDDLReader
sys.dont_write_bytecode = True
root = Path(sys.argv[1]).resolve() / 'plan-bench'
out = Path(sys.argv[2]).resolve()
out.mkdir(parents=True, exist_ok=True)
original_path = root / 'prompts/logistics/task_5_plan_generalization.json'
data = json.loads(original_path.read_text())
config = yaml.safe_load((root / 'configs/logistics.yaml').read_text())
source = (root / 'utils/pddl_to_text.py').read_text().replace('[chr for chr in obj if chr.isdigit()]', "obj[1:].split('-')")
renderer = {}
exec(compile(source, 'patched-upstream-pddl-to-text', 'exec'), renderer)
domain = root / 'instances' / config['domain_file']
cache = {}
audit = []
with tempfile.TemporaryDirectory() as tmp:
    os.chdir(tmp)
    for row in data['instances']:
        query = config['domain_intro']
        for i in [*row['example_instance_ids'], row['instance_id']]:
            instance = root / 'instances' / config['generalized_instance_dir'] / config['instances_template'].format(i)
            if i not in cache:
                planfile = Path(tmp) / f'plan-{i}'
                process = subprocess.run(['/opt/downward/fast-downward.py', '--plan-file', str(planfile), str(domain), str(instance), '--search', 'astar(lmcut())'], capture_output=True, text=True, timeout=600)
                (out / f'planner-{i}.log').write_text(process.stdout + process.stderr)
                if process.returncode != 0 or not planfile.exists():
                    raise RuntimeError(f'Planner failed for instance {i}: {process.returncode}')
                validation = subprocess.run(['validate', str(domain), str(instance), str(planfile)], capture_output=True, text=True, timeout=30)
                assert 'Plan valid' in validation.stdout, validation.stdout
                cache[i] = planfile.read_text()
                (out / f'instance-{i}.plan').write_text(cache[i])
            Path('sas_plan').write_text(cache[i])
            reader = PDDLReader(raise_on_error=True)
            reader.parse_domain(str(domain))
            problem = reader.parse_instance(str(instance))
            query += renderer['fill_template'](*renderer['instance_to_text'](problem, i != row['instance_id'], config))
        before = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
        row['query'] = query
        # The oracle will translate PDDL object names using the same vocabulary.
        row['ground_truth_plan'] = '\n'.join(line for line in cache[row['instance_id']].splitlines() if not line.startswith(';')) + '\n'
        audit.append(dict(instance_id=row['instance_id'], before_sha256=before,
                          after_sha256=hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()))
        print(f"Repaired {row['instance_id']}", flush=True)
(out / original_path.name).write_text(json.dumps(data, indent=2)+'\n')
(out / 'repair-audit.json').write_text(json.dumps(dict(records=audit, planner='1eef26b2cbf599a1894606aa898d9d49e1034cb9', search='astar(lmcut())', source_sha256=hashlib.sha256(original_path.read_bytes()).hexdigest()), indent=2)+'\n')
