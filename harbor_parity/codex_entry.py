"""Container entry point matching Harbor 0.27.0's basic Codex invocation."""

import json
import os
from pathlib import Path
import sys

home = Path("/installed-agent/codex-home")
home.mkdir(parents=True, exist_ok=True)
os.environ["CODEX_HOME"] = str(home)
os.environ["CODEX_API_KEY"] = ""
auth = home / "auth.json"
auth.write_text(json.dumps({"OPENAI_API_KEY": os.environ["OPENAI_API_KEY"]}))
auth.chmod(0o600)
base_url = os.environ.get("OPENAI_BASE_URL")
model, effort, search = sys.argv[1:]
config = ""
if model == "gpt-6-luna":
    # Codex 0.118.0 drops the effort field for models outside its bundled catalog.
    config = 'model_supports_reasoning_summaries = true\nmodel_reasoning_summary = "none"\n'
if base_url:
    # Custom Responses providers default to HTTP; built-in OpenAI enables WebSockets.
    config += ('model_provider = "parity"\n[model_providers.parity]\n'
              'name = "Parity API"\nwire_api = "responses"\n'
              'requires_openai_auth = true\nsupports_websockets = false\n'
              'base_url = ' + json.dumps(base_url) + "\n")
(home / "config.toml").write_text(config)
os.execvp("codex", ["codex", "exec", "--dangerously-bypass-approvals-and-sandbox",
                    "--skip-git-repo-check", "--model", model, "--json",
                    "--enable", "unified_exec", "-c", f"model_reasoning_effort={effort}",
                    "-c", f"web_search={search}", "--",
                    Path("/instruction.md").read_text()])
