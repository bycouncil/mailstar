"""Load and check the TOML config file."""

from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CONFIG = "~/.config/mailstar/config.toml"
DEFAULT_MODELS = {
    "claude-cli": "haiku",
    "anthropic-api": "claude-haiku-5-5",
    "gemini-api": "gemini-3.5-flash-lite",
}
KEY_ENVS = {"anthropic-api": "ANTHROPIC_API_KEY", "gemini-api": "GEMINI_API_KEY"}
PROVIDERS = {
    "Claude subscription": ("claude-cli", "claude_oauth_token"),
    "Claude API": ("anthropic-api", "anthropic_api_key"),
    "Gemini API": ("gemini-api", "gemini_api_key"),
}


class ConfigError(Exception):
    pass


@dataclass
class Account:
    name: str
    username: str
    host: str | None = None
    port: int = 993
    mailbox: str = "INBOX"
    password_file: str | None = None
    password_env: str | None = None
    secret: str | None = field(default=None, init=False, repr=False)

    def password(self) -> str:
        if self.secret:
            return self.secret.strip()
        if self.password_env:
            value = os.environ.get(self.password_env)
            if not value:
                raise ConfigError(f"{self.name}: environment variable {self.password_env} is empty")
            return value.strip()
        if self.password_file:
            path = Path(self.password_file).expanduser()
            try:
                return path.read_text(encoding="utf-8").strip()
            except OSError as err:
                raise ConfigError(f"{self.name}: can't read password file {path}: {err}") from err
        raise ConfigError(f"{self.name}: set password_file or password_env")


@dataclass
class Backend:
    kind: str = "claude-cli"
    model: str | None = None
    claude_path: str = "claude"
    restricted: bool = True
    cli_extra_args: list[str] = field(default_factory=list)
    api_key_env: str | None = None
    timeout_seconds: int = 240

    def resolved_model(self) -> str:
        if self.model:
            return self.model
        return DEFAULT_MODELS[self.kind]

    def resolved_key_env(self) -> str:
        return self.api_key_env or KEY_ENVS[self.kind]


@dataclass
class Config:
    path: Path
    accounts: list[Account]
    backend: Backend
    rules_file: Path | None
    state_file: Path
    lock_file: Path
    interval_minutes: float = 15
    batch_size: int = 25
    max_per_cycle: int = 200
    body_chars: int = 1500
    fetch_bytes: int = 65536
    first_run_backfill_days: int = 1
    skip_seen: bool = False
    dry_run: bool = False
    use_history: bool = True
    rules_text: str | None = None
    alert_action: str | None = None

    def rules(self) -> str:
        if self.rules_text is not None:
            return self.rules_text
        try:
            return self.rules_file.read_text(encoding="utf-8").strip()
        except OSError as err:
            raise ConfigError(f"can't read rules file {self.rules_file}: {err}") from err


def _resolve(base: Path, value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (base / path)


RULES_INTRO = """# What to star

Star an email only if I'd be sorry to miss it today. Aim to star about 1 in 10
emails or fewer. When unsure, don't star."""


def _rules_from_options(options: dict) -> str:
    parts = [RULES_INTRO]
    for key, heading in (("star", "Star"), ("dont_star", "Don't star")):
        rules = [entry["rule"].strip() for entry in options.get(key) or [] if entry.get("rule", "").strip()]
        if rules:
            parts.append("\n".join([f"## {heading}", *(f"- {rule}" for rule in rules)]))
    return "\n\n".join(parts)


def load_options(path: str | os.PathLike) -> Config:
    """Read the settings Home Assistant saves from the app's Configuration tab."""
    options_path = Path(path)
    try:
        options = json.loads(options_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        raise ConfigError(f"can't read {options_path}: {err}") from err

    provider = options.get("ai_provider") or "Claude subscription"
    if provider not in PROVIDERS:
        raise ConfigError(f"ai_provider must be one of {', '.join(PROVIDERS)}")
    kind, credential = PROVIDERS[provider]
    if not options.get(credential):
        raise ConfigError(f"{provider} needs {credential}")

    accounts, passwords = [], []
    for entry in options.get("accounts") or []:
        entry = {key: value for key, value in entry.items() if value not in (None, "")}
        passwords.append(entry.pop("password", None))
        folder = entry.get("mailbox", "INBOX")
        email = entry.get("username", "")
        entry["name"] = email if folder == "INBOX" else f"{email} {folder}"
        accounts.append(entry)
    if not accounts:
        raise ConfigError("no email accounts yet")

    general = {key: options[key] for key in ("interval_minutes", "dry_run", "use_history") if key in options}
    cfg = _build({"general": general, "backend": {"kind": kind}, "accounts": accounts}, options_path)
    for acct, password in zip(cfg.accounts, passwords):
        if not password:
            raise ConfigError(f"{acct.name}: password is empty")
        acct.secret = password
    cfg.rules_file = None
    cfg.rules_text = _rules_from_options(options)
    cfg.alert_action = options.get("alert_action")
    return cfg


def load(path: str | os.PathLike | None = None) -> Config:
    options_path = os.environ.get("MAILSTAR_OPTIONS")
    if options_path and not path:
        return load_options(options_path)
    cfg_path = Path(path or os.environ.get("MAILSTAR_CONFIG") or DEFAULT_CONFIG).expanduser()
    try:
        data = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    except FileNotFoundError as err:
        raise ConfigError(f"no config at {cfg_path} (copy config.example.toml there)") from err
    except tomllib.TOMLDecodeError as err:
        raise ConfigError(f"{cfg_path}: {err}") from err
    return _build(data, cfg_path)


def _build(data: dict, cfg_path: Path) -> Config:
    base = cfg_path.parent
    general = dict(data.get("general", {}))
    state_dir = Path(os.environ.get("XDG_STATE_HOME", "~/.local/state")).expanduser() / "mailstar"

    accounts = []
    names = set()
    for raw in data.get("accounts", []):
        try:
            acct = Account(**raw)
        except TypeError as err:
            raise ConfigError(f"bad [[accounts]] entry: {err}") from err
        if acct.name in names:
            raise ConfigError(f"duplicate account name {acct.name!r}")
        names.add(acct.name)
        accounts.append(acct)
    if not accounts:
        raise ConfigError("add at least one [[accounts]] entry")

    try:
        backend = Backend(**data.get("backend", {}))
    except TypeError as err:
        raise ConfigError(f"bad [backend] section: {err}") from err
    if backend.kind not in DEFAULT_MODELS:
        raise ConfigError(f"backend.kind must be one of {', '.join(DEFAULT_MODELS)}")

    rules_file = _resolve(base, general.pop("rules_file", "rules.md"))
    state_file = _resolve(base, general.pop("state_file", str(state_dir / "state.json")))
    lock_file = state_file.with_suffix(".lock")
    try:
        cfg = Config(
            path=cfg_path,
            accounts=accounts,
            backend=backend,
            rules_file=rules_file,
            state_file=state_file,
            lock_file=lock_file,
            **general,
        )
    except TypeError as err:
        raise ConfigError(f"bad [general] section: {err}") from err
    if cfg.batch_size < 1 or cfg.max_per_cycle < 1:
        raise ConfigError("batch_size and max_per_cycle must be at least 1")
    return cfg
