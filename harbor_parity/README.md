# PlanBench original-side parity support

This branch prepares and scores the original multi-task PlanBench prompts for comparison with the [Harbor adapter](https://github.com/harbor-framework/adapters/pull/173).

## Source repairs

The source base is `fc638a1aff7df3fe7a1a1d289fa2c04cc24dc284`. The following repairs apply to both runners.

1. Valid plans in verification feedback now return a valid-plan message. The 49 null references in `blocksworld_3/task_3_plan_verification_with_llm_plans.json` were independently verified with VAL before being filled.
2. Mystery state parsing correctly handles both objects of binary relations and zero-argument predicates.
3. Logistics execution prompts leave the templates for `airplane`, `city`, `location`, `obj` and `truck` blank. Both scorers omit these five types from the parsed response and the reference. The oracle uses the same vocabulary as the worked examples. The sorted lists of `at`, `in`, `in-city` and `airport` facts must match exactly. Verification scoring is unchanged.
4. Obfuscated plan parsing materializes dictionary keys before indexing and uses the selected action's template.
5. Logistics numeric object rendering preserves entire numeric components. Twelve stale generalization prompt/reference records are regenerated from the checked-in PDDL, preserving example IDs and using the original template functions. Fast Downward `1eef26b2cbf599a1894606aa898d9d49e1034cb9` with `astar(lmcut())` generated the replacement plans, all checked with VAL.

The Harbor side must use these same repaired files. No tasks are excluded.

## Prepare inputs

Use Python 3.12+ with PyYAML 6.0.2.

```bash
python harbor_parity/prepare.py --split parity --output /tmp/planbench-inputs.json
```

The subset has 1,563 tasks: independently rank instance IDs in each of the 53 domain/task files by SHA-256 of `planbench-parity-42:{domain}:{file_stem}:{instance_id}` and retain `ceil(N/10)`. `--split full` includes all 15,568 records. `--task-ids` selects a sanity cohort.

## Run Codex

Set `ADAPTER` to the absolute path of `src/planbench` in the adapters checkout. Build the task environment and add Node 22.23.5 and Codex CLI 0.118.0 for both agents. Use one local image ID for all paired runs. Base images and packages can change between builds.

```bash
docker build -t planbench-task:local "$ADAPTER/src/planbench/task-template/environment"
docker build -t planbench-codex:0.118.0 - < harbor_parity/validation/Dockerfile.codex
export MATCHED_AGENT_IMAGE=$(docker image inspect --format '{{.Id}}' planbench-codex:0.118.0)
```

Supply `OPENAI_API_KEY` through the environment. For a custom Responses endpoint, set `OPENAI_BASE_URL` to the same container-accessible URL on both sides. The original runner starts a fresh container per prompt and scores the saved answer separately. The agent image includes VAL and Tarski. Reference data stays outside the agent container.

```bash
python harbor_parity/run_codex.py --inputs /tmp/planbench-inputs.json \
  --output-dir /tmp/planbench-run-1 --image "$MATCHED_AGENT_IMAGE" \
  --codex-version 0.118.0 --model gpt-6-luna --reasoning-effort low \
  --web-search disabled --answer-file answer.txt --timeout 1800
```

To run the same inputs on Harbor, set `TASKS` to the adapter's generated task directory. The helper compares the prompts byte for byte and sets the image ID in fresh copies. It writes the matching endpoint settings to a local TOML file.

```bash
python harbor_parity/validation/match_tasks.py /tmp/planbench-inputs.json "$TASKS" \
  /tmp/planbench-matched "$MATCHED_AGENT_IMAGE" --base-config "$ADAPTER/codex-luna.toml" \
  --codex-config /tmp/planbench-codex.toml
harbor run -p /tmp/planbench-matched -a codex -m openai/gpt-6-luna \
  --ak version=0.118.0 --ak config=/tmp/planbench-codex.toml \
  --ak reasoning_effort=low --ak web_search=disabled
```

Use a fresh output directory per round. Retain the execution logs, answer presence and errors for each attempt. Exclude rate-limit rejections from scoring and retry them on either side.

## Reproduce the verification follow-up

The [design](validation/verification_design.json) specifies six rounds on the original 159 verification tasks. Generate their order from the parity input file.

```bash
python harbor_parity/validation/verification_schedule.py /tmp/planbench-inputs.json /tmp/verification
```

Round 0 is a separate six-pair sanity check. Rounds 1–6 each contain 159 pairs. Substitute the appropriate round's `inputs.json` in both commands. For each pair, `order.json` lists which runner sends the first model request. The order reverses for each task in the second round of each two-round block. Use independent sessions and enforce the order when dispatching the requests. The example commands run each side independently. Report all six rounds separately from the original three.

Codex CLI 0.118.0 omits the reasoning setting for models outside its catalog unless support is enabled. The follow-up sets `model_supports_reasoning_summaries = true` and `model_reasoning_summary = "none"` on both sides, then checks that the outgoing request contains `"reasoning": {"effort": "low"}`. The original three rounds and the earlier six diagnostic rounds requested low effort through the CLI without these overrides. To reproduce that configuration, take `run_codex.py` and `codex_entry.py` together from `71dc1e4`, and pass an empty TOML file as `--base-config` to the Harbor helper. Keep the current scorer on both sides for regrading.

## Score an answer

Run scoring in a separate environment with NumPy 1.26.4, Tarski 0.8.2, PyYAML 6.0.2 and VAL (`VAL` points to its binary directory):

```bash
python harbor_parity/score.py --domain blocksworld --category task_1_plan_generation \
  --instance-id 2 --answer /tmp/answer.txt --output /tmp/score.json
```

For optimality tasks add `--optimal-costs /path/to/summary.json`, generated by independently running A* LM-cut on every original optimality instance. All 1,692 reference lengths matched the computed optimal costs.

The scorer loads the original ResponseEvaluator methods and utilities from their AST and substitutes single-record I/O and the independently verified planner-cost cache. Both runners check action names, argument counts and instance objects before invoking VAL. Malformed actions and recognized invalid plans score zero. Unexpected validator failures raise an error.

A missing answer file scores zero. If a saved answer produces no actions, VAL can accept it when the goal already holds. This applies to 307 replanning tasks.

## Validation

All 1,563 parity task IDs and prompts match the Harbor tasks byte for byte. Run the grading checks from the repository root in the scoring environment.

```bash
python harbor_parity/validation/test_grading.py
```

## Reproduce data repairs and optimal-cost checks

These scripts use the installed `/opt/downward/fast-downward.py` and `validate` on PATH; run them in the pinned planner environment described above:

```bash
python harbor_parity/validation/regenerate_logistics.py /path/to/this/repo /tmp/logistics-repair
python harbor_parity/validation/audit_optimal_costs.py /path/to/this/repo /tmp/optimal-costs
```

Regeneration writes output files separately instead of overwriting the source. The checked-in logistics repair manifest records the original and regenerated row hashes. Planner logs and VAL checks are retained with the output. The optimal-cost script caches completed instances by the combined domain/problem content hash and validates each produced plan with VAL before recording its cost.
