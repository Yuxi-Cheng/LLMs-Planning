"""Reproduce the fixed order of first API requests in the PlanBench verification follow-up."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path


def rank(ids, seed):
    def key(task_id):
        return sha256(f"planbench-review-173:{seed}:{task_id}".encode()).digest()

    return sorted(ids, key=key)


def schedule(rows, rnd):
    groups = defaultdict(list)
    for task_id, row in rows.items():
        groups[row["domain"], row["category"]].append(task_id)
    order = {}
    sides = ["original", "harbor"] if rnd % 2 else ["harbor", "original"]
    for _, ids in sorted(groups.items()):
        if rnd == 0:
            ids = rank(ids, "pilot")[:1]
        for task_id in rank(ids, (rnd + 1) // 2):
            order[task_id] = sides
            sides = sides[::-1]
    inputs = [rows[tid] for tid in rank(order, f"queue-{rnd}")]
    return order, inputs


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("inputs", type=Path, help="JSON from prepare.py --split parity")
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    design = json.loads(Path(__file__).with_name("verification_design.json").read_text())
    if sha256(args.inputs.read_bytes()).hexdigest() != design["formal_inputs_sha256"]:
        cli.error("Use the frozen parity input file")
    rows = {r["task_id"]: r for r in json.loads(args.inputs.read_text()) if "verification" in r["category"]}
    for stage in design["stages"]:
        rnd = stage["round"]
        order, inputs = schedule(rows, rnd)
        folder = args.output / f"r{rnd}"
        folder.mkdir(parents=True, exist_ok=True)
        for filename, data, field in (("order.json", order, "order_hash"), ("inputs.json", inputs, "input_hash")):
            raw = (json.dumps(data, indent=2) + "\n").encode()
            if sha256(raw).hexdigest() != stage[field]:
                raise ValueError(f"Round {rnd} does not match the frozen {filename}")
            (folder / filename).write_bytes(raw)
        print(f"Round {rnd}: {len(inputs)} pairs")


if __name__ == "__main__":
    main()
