"""Remember, per account, the last message UID that was sorted and the stars added."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
from pathlib import Path


MAX_STARS = 60


class State:
    def __init__(self, path: Path):
        self.path = path
        self.data: dict = {"accounts": {}}
        if path.exists():
            self.data = json.loads(path.read_text(encoding="utf-8"))
            self.data.setdefault("accounts", {})

    def get(self, account: str) -> dict | None:
        return self.data["accounts"].get(account)

    def set(self, account: str, uidvalidity: int, last_uid: int) -> None:
        entry = self.data["accounts"].setdefault(account, {"starred": []})
        entry.update(uidvalidity=uidvalidity, last_uid=last_uid)
        self.save()

    def add_stars(self, account: str, stars: list[dict]) -> None:
        entry = self.data["accounts"][account]
        entry["starred"] = (entry.get("starred", []) + stars)[-MAX_STARS:]
        self.save()

    def ignore_stars(self, account: str, ids: list[str]) -> None:
        """Older versions didn't note which stars they added, so don't learn from the ones already there."""
        self.data["accounts"][account].update(starred=[], ignored_stars=ids)
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)


class AlreadyRunning(Exception):
    pass


@contextlib.contextmanager
def single_instance(lock_path: Path):
    """Stop a second copy from running at the same time (e.g. timer overlap)."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as err:
            raise AlreadyRunning(str(lock_path)) from err
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
