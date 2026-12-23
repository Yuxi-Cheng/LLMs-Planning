"""Score one saved answer through the original ResponseEvaluator methods."""
import argparse
import ast
from functools import partial
import importlib.util
import json
import os
from pathlib import Path
import sys
import subprocess
import tempfile
from types import SimpleNamespace
import yaml
from tarski.io import PDDLReader


def val_verdict(result):
    lines = {line.strip() for line in (result.stdout + '\n' + result.stderr).splitlines()}
    if result.returncode == 0 and 'Plan valid' in lines:
        return True
    if result.returncode == 1 and lines.intersection({'Plan invalid', 'Plan failed to execute'}):
        return False
    if result.returncode == 0 and any(line.lstrip(',') == 'Bad plan description!' for line in lines):
        return False
    if result.returncode == 255 and lines.intersection({
        'Error: Bad operator in plan!', 'Error: Error in type-checking!', 'Error in type-checking!'
    }):
        return False
    raise RuntimeError(f'VAL did not produce an expected verdict (exit {result.returncode})')


def checked_validate_plan(domain, instance, plan_file, *, parser):
    reader = PDDLReader(raise_on_error=True)
    reader.parse_domain(str(domain))
    problem = reader.parse_instance(str(instance))
    if not parser.valid_plan_arguments(Path(plan_file).read_text(), problem):
        return False
    result = subprocess.run(
        [str(Path(os.environ['VAL']) / 'validate'), str(domain), str(instance), str(plan_file)],
        capture_output=True, text=True, timeout=60,
    )
    return val_verdict(result)


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--domain',required=True)
    p.add_argument('--category',required=True)
    p.add_argument('--instance-id',type=int,required=True)
    p.add_argument('--answer',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--optimal-costs',type=Path)
    a=p.parse_args()
    a.answer=a.answer.resolve()
    root=Path(__file__).resolve().parents[1]/'plan-bench'
    sys.path.insert(0,str(root))
    from model_parser.writer_new import ModelWriter
    spec=importlib.util.spec_from_file_location('text_parser',root/'utils/text_to_pddl.py')
    parser=importlib.util.module_from_spec(spec);spec.loader.exec_module(parser)
    config=yaml.safe_load((root/'configs'/f'{a.domain}.yaml').read_text())
    rows=json.loads((root/'prompts'/a.domain/f'{a.category}.json').read_text())['instances']
    row=next(r for r in rows if r['instance_id']==a.instance_id)
    row['llm_raw_response']=a.answer.read_text() if a.answer.is_file() else None
    ns=dict(validate_plan=partial(checked_validate_plan, parser=parser),os=os,yaml=yaml,PDDLReader=PDDLReader,ModelWriter=ModelWriter,
            text_to_state=parser.text_to_state,text_to_plan=parser.text_to_plan,tqdm=lambda xs:xs)
    if 'execution' in a.category:
        row['ground_truth_plan'] = parser.visible_state(row['ground_truth_plan'], config)
        ns['text_to_state'] = lambda text, data: parser.visible_state(parser.text_to_state(text, data), data)
    utility=ast.parse((root/'utils/__init__.py').read_text())
    functions=[n for n in utility.body if isinstance(n,ast.FunctionDef) and n.name in ('get_cost_gpt_3',)]
    cls=next(n for n in ast.parse((root/'response_evaluation.py').read_text()).body if isinstance(n,ast.ClassDef) and n.name=='ResponseEvaluator')
    exec(compile(ast.fix_missing_locations(ast.Module(body=functions+[cls],type_ignores=[])),'upstream-evaluator','exec'),ns)
    evaluator=ns['ResponseEvaluator'].__new__(ns['ResponseEvaluator'])
    evaluator.data=config;evaluator.verbose=False;evaluator.specified_instances=[]
    folder=config['generalized_instance_dir'] if 'generalization' in a.category else config['instance_dir']
    evaluator.instance=str(root/'instances'/folder/config['instances_template'])
    evaluator.domain_pddl=str(root/'instances'/config['domain_file'])
    evaluator.llm_plan_file='answer.plan'
    evaluator._set_task_params=lambda **kwargs:None
    evaluator.load_json=lambda *args:{'instances':[row]}
    evaluator.save_json=lambda *args:None
    cost=0
    if 'optimality' in a.category:
        costs=json.loads(a.optimal_costs.read_text())['records']
        cost=next(r['optimal_cost'] for r in costs if r['domain']==a.domain and r['instance_id']==a.instance_id)
    evaluator.get_executor=lambda *args:SimpleNamespace(cost=cost)
    verification='verification' in a.category
    fields=['llm_correct_binary','llm_correct_w_type','llm_correct_w_expl'] if verification else ['llm_correct']
    a.output=a.output.resolve()
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        if a.answer.is_file() and row['llm_raw_response'] is not None:
            # Upstream skips an empty string. An existing empty file can encode
            # a legal zero-step plan; a blank line preserves parsing semantics.
            if row['llm_raw_response']=='':row['llm_raw_response']='\n'
            method=evaluator.evaluate_verification if verification else (evaluator.evaluate_state if 'execution' in a.category else evaluator.evaluate_plan)
            try:method(a.category)
            except (KeyError,IndexError,ValueError):pass
    result=dict(task_id=f'planbench-{a.domain}-{a.category}-{a.instance_id}'.replace('_','-'),
                answer_present=a.answer.is_file(),metrics={field:float(row.get(field,False)) for field in fields})
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(result,indent=2)+'\n')

if __name__=='__main__':main()
