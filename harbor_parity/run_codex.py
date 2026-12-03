"""Run prepared original prompts in isolated Codex containers (Python 3.12+)."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time


def docker(*args, **kwargs):
    return subprocess.run(["docker", *args], check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--codex-version", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--reasoning-effort", required=True)
    parser.add_argument("--web-search", choices=["disabled", "cached", "live"], required=True)
    parser.add_argument("--answer-file", choices=["answer.txt", "plan.txt"], required=True)
    parser.add_argument("--timeout", type=int, default=1800)
    args = parser.parse_args()
    if not os.environ.get("OPENAI_API_KEY"):
        parser.error("Set OPENAI_API_KEY in the environment")
    records = json.loads(args.inputs.read_text())
    if not records:
        parser.error("Input cohort is empty")
    args.output_dir.mkdir(parents=True, exist_ok=False)
    image_id = docker("image", "inspect", "--format", "{{.Id}}", args.image,
                      capture_output=True, text=True).stdout.strip()
    manifest = dict(image=image_id, codex_version=args.codex_version, model=args.model,
                    reasoning_effort=args.reasoning_effort, web_search=args.web_search,
                    timeout_sec=args.timeout, cpus=1, memory_mb=2048,
                    inputs_sha256=hashlib.sha256(args.inputs.read_bytes()).hexdigest())
    (args.output_dir / "config.json").write_text(json.dumps(manifest, indent=2) + "\n")
    for record in records:
        output = args.output_dir / record["task_id"]
        output.mkdir()
        # Only the prompt enters the agent container; records and gold labels stay outside.
        prompt = output / "instruction.md"
        prompt.write_text(record["prompt"])
        container = docker("create", "--cpus", "1", "--memory", "2048m",
                           "-e", "OPENAI_API_KEY", "-e", "OPENAI_BASE_URL",
                           "-w", "/app", image_id, "sleep", "infinity",
                           capture_output=True, text=True).stdout.strip()
        started = time.monotonic()
        try:
            docker("start", container, stdout=subprocess.DEVNULL)
            version = docker("exec", container, "codex", "--version",
                             capture_output=True, text=True).stdout.strip()
            if version != f"codex-cli {args.codex_version}":
                raise ValueError(f"Unexpected Codex version: {version}")
            docker("cp", str(prompt), f"{container}:/instruction.md")
            docker("cp", str(Path(__file__).with_name("codex_entry.py")),
                   f"{container}:/codex_entry.py")
            command = ["docker", "exec", container, "python", "/codex_entry.py",
                       args.model, args.reasoning_effort, args.web_search]
            with (output / "agent.log").open("w") as log:
                try:
                    result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                            timeout=args.timeout, check=False)
                    status = dict(status="completed" if result.returncode == 0 else "agent_error",
                                  returncode=result.returncode)
                except subprocess.TimeoutExpired:
                    docker("kill", container, stdout=subprocess.DEVNULL)
                    status = dict(status="timeout")
            # docker cp works on stopped containers too, preserving partial timeout answers.
            copied = subprocess.run(["docker", "cp", f"{container}:/app/{args.answer_file}",
                                     str(output / args.answer_file)], capture_output=True, text=True)
            sessions = subprocess.run(["docker", "cp",
                                       f"{container}:/installed-agent/codex-home/sessions",
                                       str(output / "sessions")], capture_output=True, text=True)
            status.update(sessions_copied=sessions.returncode == 0,
                          session_copy_stderr=sessions.stderr,
                          answer_present=copied.returncode == 0,
                          artifact_copy_stderr=copied.stderr,
                          elapsed_sec=time.monotonic() - started)
            (output / "status.json").write_text(json.dumps(status, indent=2) + "\n")
            print(record["task_id"], status["status"], flush=True)
        finally:
            docker("rm", "-f", container, stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    main()
