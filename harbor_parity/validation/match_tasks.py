"""Make evaluation-only Harbor task copies using the original runner's image."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("inputs", type=Path, help="Prepared inputs or a single verification round")
    cli.add_argument("tasks", type=Path, help="Generated Harbor tasks")
    cli.add_argument("output", type=Path, help="New directory for the matched tasks")
    cli.add_argument("image", help="Locally built Codex Docker image")
    cli.add_argument("--base-config", type=Path, required=True, help="Adapter's codex-luna.toml")
    cli.add_argument("--codex-config", type=Path, required=True, help="Output TOML for Harbor")
    args = cli.parse_args()
    image_id = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", args.image], text=True
    ).strip()
    rows = json.loads(args.inputs.read_text())
    args.output.mkdir(parents=True)
    for row in rows:
        task_id = row["task_id"]
        src = args.tasks / task_id
        if (src / "instruction.md").read_bytes() != row["prompt"].encode():
            raise ValueError(f"Prompt mismatch for {task_id}")
        dst = shutil.copytree(src, args.output / task_id)
        config = dst / "task.toml"
        prefix = "[environment]\n"
        config.write_text(config.read_text().replace(prefix, prefix + f'docker_image = "{image_id}"\n'))

    config = args.base_config.read_text()
    if url := os.environ.get("OPENAI_BASE_URL"):
        config += (
            '\nmodel_provider = "parity"\n[model_providers.parity]\n'
            'name = "Parity API"\nwire_api = "responses"\n'
            'requires_openai_auth = true\nsupports_websockets = false\n'
            f"base_url = {json.dumps(url)}\n"
        )
    args.codex_config.write_text(config)
    print(f"Prepared {len(rows)} task copies with image {image_id}")


if __name__ == "__main__":
    main()
