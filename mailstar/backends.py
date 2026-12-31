"""Ways to ask the model: Claude Code (your Claude plan), the Claude API or the Gemini API."""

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
    """The model couldn't answer now (limit hit, network, login). Try again later."""


def ask(backend: Backend, prompt: str) -> str:
    if backend.kind == "claude-cli":
        return _ask_cli(backend, prompt)
    if backend.kind == "gemini-api":
        return _ask_gemini(backend, prompt)
    return _ask_anthropic(backend, prompt)


def cli_command(backend: Backend) -> list[str]:
    cmd = [
        backend.claude_path,
        "-p",
        "--model", backend.resolved_model(),
        "--output-format", "json",
        "--tools", "",
        "--strict-mcp-config",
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


ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"


def _post(backend: Backend, url: str, key_header: str, headers: dict, body: dict) -> dict:
    env = backend.resolved_key_env()
    key = os.environ.get(env, "").strip()
    if not key:
        raise BackendError(f"environment variable {env} is empty")
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={key_header: key, "content-type": "application/json", **headers},
    )
    try:
        with urllib.request.urlopen(req, timeout=backend.timeout_seconds) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", "replace")[:500]
        raise BackendError(f"API {err.code}: {detail}") from err
    except (OSError, ValueError) as err:
        raise BackendError(f"API: {err}") from err


def _ask_anthropic(backend: Backend, prompt: str) -> str:
    data = _post(backend, ANTHROPIC_URL, "x-api-key", {"anthropic-version": "2023-06-01"}, {
        "model": backend.resolved_model(),
        "max_tokens": 2000,
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": prompt}],
    })
    return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")


def _ask_gemini(backend: Backend, prompt: str) -> str:
    data = _post(backend, GEMINI_URL, "x-goog-api-key", {"api-revision": "2026-05-20"}, {
        "model": backend.resolved_model(),
        "system_instruction": SYSTEM_PROMPT,
        "input": prompt,
        "store": False,  # otherwise Google keeps the email text
    })
    return parse_gemini(data)


def parse_gemini(data: dict) -> str:
    if data.get("status") != "completed":
        raise BackendError(f"Gemini: status {data.get('status')}")
    return "".join(
        part.get("text", "")
        for step in data.get("steps", []) if step.get("type") == "model_output"
        for part in step.get("content", []) if part.get("type") == "text"
    )
