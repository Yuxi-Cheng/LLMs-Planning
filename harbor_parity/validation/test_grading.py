"""Regression tests for the PlanBench parity parser and VAL entry point."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

import yaml

BASE = Path(__file__).resolve().parents[2]
PLANBENCH = BASE / "plan-bench"
SCORER = BASE / "harbor_parity/score.py"


def score(domain, category, instance, answer):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "answer.txt"
        if answer is not None:
            path.write_text(answer)
        result = path.with_suffix(".json")
        subprocess.run(
            [sys.executable, str(SCORER), "--domain", domain, "--category", category,
             "--instance-id", str(instance), "--answer", str(path), "--output", str(result)],
            check=True, capture_output=True, text=True,
        )
        return json.loads(result.read_text())["metrics"]["llm_correct"]


class GradingTests(unittest.TestCase):
    def test_logistics_execution(self):
        config = yaml.safe_load((PLANBENCH / "configs/logistics.yaml").read_text())
        path = PLANBENCH / "prompts/logistics/task_7_plan_execution.json"
        rows = json.loads(path.read_text())["instances"]
        parser = runpy.run_path(str(PLANBENCH / "utils/text_to_pddl.py"))
        render = runpy.run_path(str(PLANBENCH / "utils/task_utils.py"))["get_state_translation"]
        hidden = {"airplane", "city", "location", "obj", "truck"}
        self.assertEqual({k for k, v in config["predicates"].items() if not v}, hidden)
        self.assertEqual(len(rows), 285)
        for row in rows:
            facts = row["ground_truth_plan"]
            expected = sorted(f for f in facts if f.split("_")[0] not in hidden)
            rendered = render(facts, config)
            self.assertNotIn(" is a ", rendered)
            self.assertEqual(sorted(parser["text_to_state"](rendered, config)), expected)
            self.assertEqual(sorted(parser["visible_state"](facts, config)), expected)
        row = rows[0]
        visible = render(row["ground_truth_plan"], config)
        for text, expected in [(visible, 1), (visible + ", truck_0 is a truck", 1),
                               (visible.split(", ", 1)[1], 0)]:
            self.assertEqual(score("logistics", path.stem, row["instance_id"], text), expected)

    def test_malformed_plan_arguments(self):
        for text in ("Use hoist0 to load the crate.", "drive truck999 from depot1 to depot2",
                     "drive truck0 from depot2 to depot1 depot0", "drive hoist1 from depot1 to depot2"):
            with self.subTest(text=text):
                self.assertEqual(score("depots", "task_1_plan_generation", 240, text), 0)

    def test_zero_step_requires_a_file(self):
        for text, expected in [(None, 0), ("", 1), ("No valid plan exists.", 1)]:
            self.assertEqual(score("blocksworld", "task_6_replanning", 28, text), expected)

    def test_validator_failure(self):
        verdict = runpy.run_path(str(SCORER))["val_verdict"]
        self.assertFalse(verdict(subprocess.CompletedProcess([], 255, "", "Error: Error in type-checking!")))
        for code, message in [(-11, ""), (255, "Bad domain file!"), (0, "")]:
            with self.assertRaises(RuntimeError):
                verdict(subprocess.CompletedProcess([], code, "", message))


if __name__ == "__main__":
    unittest.main()
