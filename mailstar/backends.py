"""Ways to ask Claude: the Claude Code CLI (your Claude plan) or the API (key)."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import urllib.error
import urllib.request

from .classify import SYSTEM_PROMPT
from .config import Backend


class BackendError(Exception):
    """Claude couldn't answer now (limit hit, network, login). Try again later."""


def ask(backend: Backend, prompt: str) -> str:
    if backend.kind == "claude-cli":
        return _ask_cli(backend, prompt)
    return _ask_api(backend, prompt)


def cli_command(backend: Backend) -> list[str]:
    cmd = [
        backend.claude_path,
        "-p",
        "--model", backend.resolved_model(),
        "--output-format", "json",
        "--tools", "",            # no tools at all: it can only answer
        "--strict-mcp-config",    # and no MCP servers
        "--no-session-persistence",
        "--system-prompt", SYSTEM_PROMPT,
    ]
    if backend.restricted:
        cmd.append("--restricted")  # also skips settings files, hooks and plugins
    return cmd + list(backend.cli_extra_args)


def _ask_cli(backend: Backend, prompt: str) -> str:
    env = dict(os.environ)
    # With an API key in the environment Claude Code would bill the key, not
    # the plan. Drop it so this backend always uses the signed-in plan.
    env.pop("ANTHROPIC_API_KEY", None)
    env.pop("ANTHROPIC_AUTH_TOKEN", None)
    # Run from an empty folder so no CLAUDE.md or project settings load.
    with tempfile.TemporaryDirectory(prefix="mailstar-") as empty:
        try:
            proc = subprocess.run(
                cli_command(backend),
                input=prompt,
                capture_output=True,
                text=True,
                cwd=empty,
                env=env,
                timeout=backend.timeout_seconds,
            )
        except FileNotFoundError as err:
            raise BackendError(f"can't find Claude Code at {backend.claude_path!r}") from err
        except subprocess.TimeoutExpired as err:
            raise BackendError(f"Claude Code took over {backend.timeout_seconds}s") from err
    return parse_cli_output(proc.returncode, proc.stdout, proc.stderr)


def parse_cli_output(returncode: int, stdout: str, stderr: str) -> str:
    result = None
    try:
        data = json.loads(stdout) if stdout.strip() else None
    except json.JSONDecodeError:
        data = None
    if isinstance(data, list):
        data = next((d for d in reversed(data) if isinstance(d, dict) and d.get("type") == "result"), None)
    if isinstance(data, dict):
        result = data
    if result is None:
        detail = (stderr or stdout or "").strip()[-500:]
        raise BackendError(f"Claude Code exited {returncode}: {detail or 'no output'}")
    if result.get("is_error") or result.get("subtype") not in (None, "success"):
        detail = str(result.get("result") or result.get("subtype") or "error")[:500]
        raise BackendError(f"Claude Code: {detail}")
    return str(result.get("result", ""))


API_URL = "https://api.anthropic.com/v1/messages"


def _ask_api(backend: Backend, prompt: str) -> str:
    key = os.environ.get(backend.api_key_env, "").strip()
    if not key:
        raise BackendError(f"environment variable {backend.api_key_env} is empty")
    body = json.dumps({
        "model": backend.resolved_model(),
        "max_tokens": 2000,
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": prompt}],
    }).encode()
    req = urllib.request.Request(
        API_URL,
        data=body,
        headers={
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=backend.timeout_seconds) as resp:
            data = json.load(resp)
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", "replace")[:500]
        raise BackendError(f"API {err.code}: {detail}") from err
    except (urllib.error.URLError, OSError) as err:
        raise BackendError(f"API: {err}") from err
    return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
