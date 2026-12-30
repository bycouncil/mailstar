"""Load and check the TOML config file."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CONFIG = "~/.config/mailstar/config.toml"


class ConfigError(Exception):
    pass


@dataclass
class Account:
    name: str
    host: str
    username: str
    port: int = 993
    mailbox: str = "INBOX"
    password_file: str | None = None
    password_env: str | None = None

    def password(self) -> str:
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
    kind: str = "claude-cli"  # "claude-cli" (Claude plan) or "anthropic-api" (API key)
    model: str | None = None
    claude_path: str = "claude"
    restricted: bool = True
    cli_extra_args: list[str] = field(default_factory=list)
    api_key_env: str = "ANTHROPIC_API_KEY"
    timeout_seconds: int = 240

    def resolved_model(self) -> str:
        if self.model:
            return self.model
        return "haiku" if self.kind == "claude-cli" else "claude-haiku-5-5"


@dataclass
class Config:
    path: Path
    accounts: list[Account]
    backend: Backend
    rules_file: Path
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

    def rules(self) -> str:
        try:
            return self.rules_file.read_text(encoding="utf-8").strip()
        except OSError as err:
            raise ConfigError(f"can't read rules file {self.rules_file}: {err}") from err


def _resolve(base: Path, value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (base / path)


def load(path: str | os.PathLike | None = None) -> Config:
    cfg_path = Path(path or os.environ.get("MAILSTAR_CONFIG") or DEFAULT_CONFIG).expanduser()
    try:
        data = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    except FileNotFoundError as err:
        raise ConfigError(f"no config at {cfg_path} (copy config.example.toml there)") from err
    except tomllib.TOMLDecodeError as err:
        raise ConfigError(f"{cfg_path}: {err}") from err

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
    if backend.kind not in ("claude-cli", "anthropic-api"):
        raise ConfigError("backend.kind must be 'claude-cli' or 'anthropic-api'")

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
