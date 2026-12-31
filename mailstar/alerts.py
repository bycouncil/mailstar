"""Tell Home Assistant when mailstar has been failing for a while."""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.request

API = "http://supervisor/core/api/services"
WAIT_SECONDS = 3600
SORTING = "sorting"

log = logging.getLogger("mailstar")


def _call(path: str = "", data: dict | None = None):
    req = urllib.request.Request(
        API + path,
        data=None if data is None else json.dumps(data).encode(),
        headers={"Authorization": f"Bearer {os.environ['SUPERVISOR_TOKEN']}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.load(resp)


def available() -> bool:
    return bool(os.environ.get("SUPERVISOR_TOKEN"))


def _service(action: str | None) -> str:
    return (action or "").strip().removeprefix("notify.")


def check(action: str | None) -> str:
    """Say where alerts go; raise if that place doesn't exist."""
    known = {s["domain"]: s["services"] for s in _call()}
    service = _service(action)
    if not service:
        return "Home Assistant notifications"
    if service not in known.get("notify", {}):
        raise ValueError(f"Home Assistant has no action notify.{service}")
    return f"notify.{service}"


def send(action: str | None, title: str, message: str) -> None:
    service = _service(action)
    if service:
        _call(f"/notify/{service}", {"title": title, "message": message, "data": {"tag": "mailstar"}})
    else:
        _call("/persistent_notification/create", {"title": title, "message": message, "notification_id": "mailstar"})


class Alerts:
    def __init__(self, action: str | None, send=send, clock=time.monotonic):
        self.action = action
        self.send = send
        self.clock = clock
        self.problems: dict[str, str] = {}
        self.since: dict[str, float] = {}
        self.told: set[str] = set()

    def update(self, problems: dict[str, str]) -> None:
        """Take one pass's problems; send an alert for new lasting ones, and one when all is well again."""
        if SORTING in problems:  # the pass stopped early, so the other accounts weren't checked
            problems = {**self.problems, **problems}
        now = self.clock()
        self.problems = problems
        self.since = {key: self.since.get(key, now) for key in problems}
        lasting = {key for key in problems if now - self.since[key] >= WAIT_SECONDS}
        try:
            if lasting - self.told:
                self.send(self.action, "mailstar needs attention", "\n".join(problems[key] for key in sorted(lasting)))
                self.told = lasting
            elif self.told and not problems:
                self.send(self.action, "mailstar is working again", "New mail is being sorted.")
                self.told = set()
            else:
                self.told &= set(problems)
        except Exception as err:
            log.warning("couldn't send the alert: %s", err)
