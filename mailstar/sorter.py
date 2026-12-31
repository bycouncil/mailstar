"""One sorting pass: find new mail, ask Claude, star what matters."""

from __future__ import annotations

import contextlib
import datetime as dt
import logging
from dataclasses import dataclass, field

from . import backends
from .alerts import SORTING
from .classify import AnswerError, build_prompt, parse_answer
from .config import Account, Config
from .extract import summarize
from .history import History, star_record
from .mailbox import STAR, Mailbox
from .state import State

log = logging.getLogger("mailstar")


class Pause(Exception):
    """Claude can't answer right now; stop this pass and catch up next time."""


@dataclass
class Result:
    checked: int = 0
    starred: list[tuple[str, int, str]] = field(default_factory=list)
    problems: dict[str, str] = field(default_factory=dict)


def _chunks(items, size):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def _start_point(cfg: Config, mb: Mailbox, today: dt.date) -> int:
    """Where to begin for a new account (or after the server reset UIDs)."""
    if cfg.first_run_backfill_days > 0:
        uids = mb.uids_since(today - dt.timedelta(days=cfg.first_run_backfill_days))
        if uids:
            return uids[0] - 1
    return mb.newest_uid()


def _classify(cfg: Config, items: list[dict], ask, examples: dict | None = None) -> list:
    refs = {i["id"] for i in items}
    prompt = build_prompt(cfg.rules(), items, examples)
    last_err = None
    for _ in range(2):
        try:
            answer = ask(cfg.backend, prompt)
        except backends.BackendError as err:
            raise Pause(str(err)) from err
        try:
            return parse_answer(answer, refs)
        except AnswerError as err:
            last_err = err
    log.warning("skipping %d emails: unusable answer twice (%s)", len(items), last_err)
    return []


class _Past:
    """Look things up in the mailbox's history, or go without if that fails."""

    def __init__(self, cfg: Config, acct: Account, state: State, imap_factory, today: dt.date):
        self.on = cfg.use_history
        self.acct, self.state = acct, state
        self.history = History(acct, imap_factory=imap_factory, today=today) if self.on else None
        self.opened = False
        self.examples: dict = {}

    def add_to(self, items: dict[int, dict], mail: dict) -> None:
        if not self.on or not items:
            return
        try:
            if not self.opened:
                self.history.__enter__()
                self.opened = True
                self._load_examples()
            facts = self.history.facts(mail)
        except Exception as err:
            log.warning("%s: sorting without mail history (%s)", self.acct.name, err)
            self.close()
            self.on = False
            return
        for uid, item in items.items():
            if facts.get(uid):
                item["history"] = facts[uid]
        log.info("%s: %d new; from people you write to: %d, answers to you: %d, important to Gmail: %d", self.acct.name,
                 len(items), *(sum(bool(f.get(key)) for f in facts.values())
                               for key in ("you_wrote_to_them", "answers_your_email", "gmail_important")))

    def _load_examples(self) -> None:
        entry = self.state.get(self.acct.name)
        starred = self.history.starred()
        if "starred" not in entry:
            self.state.ignore_stars(self.acct.name, [s["id"] for s in starred])
            entry = self.state.get(self.acct.name)
        self.examples = self.history.examples(entry["starred"], set(entry.get("ignored_stars", [])), starred)

    def close(self) -> None:
        if self.opened:
            self.history.__exit__()
            self.opened = False


def sort_account(cfg: Config, acct: Account, state: State, result: Result,
                 ask=backends.ask, imap_factory=None, today: dt.date | None = None) -> None:
    today = today or dt.date.today()
    with Mailbox(acct, imap_factory=imap_factory) as mb:
        saved = state.get(acct.name)
        if saved is None or saved.get("uidvalidity") != mb.uidvalidity:
            last = _start_point(cfg, mb, today)
            state.set(acct.name, mb.uidvalidity, last)
            log.info("%s: starting after UID %d", acct.name, last)
        else:
            last = int(saved["last_uid"])

        uids = mb.uids_after(last)[: cfg.max_per_cycle]
        with contextlib.closing(_Past(cfg, acct, state, imap_factory, today)) as past:
            for chunk in _chunks(uids, cfg.batch_size):
                fetched = mb.fetch(chunk, cfg.fetch_bytes)
                items, by_ref, mail = {}, {}, {}
                for n, msg in enumerate(fetched, 1):
                    if STAR in msg.flags or (cfg.skip_seen and r"\Seen" in msg.flags):
                        continue
                    ref = f"m{n}"
                    try:
                        summary = summarize(msg.raw, cfg.body_chars)
                    except Exception as err:
                        log.warning("%s: UID %d unreadable (%s), skipped", acct.name, msg.uid, err)
                        continue
                    items[msg.uid] = summary.as_dict(ref)
                    mail[msg.uid] = summary
                    by_ref[ref] = msg.uid

                past.add_to(items, mail)
                decisions = _classify(cfg, list(items.values()), ask, past.examples) if items else []
                to_star = [by_ref[d.ref] for d in decisions]
                if to_star and not cfg.dry_run:
                    mb.star(to_star)
                    state.add_stars(acct.name, [s for s in map(star_record, (mail[uid] for uid in to_star)) if s])
                for d in decisions:
                    result.starred.append((acct.name, by_ref[d.ref], d.why))
                    log.info("%s: %s UID %d (%s)", acct.name,
                             "would star" if cfg.dry_run else "starred", by_ref[d.ref], d.why)
                result.checked += len(items)
                state.set(acct.name, mb.uidvalidity, max(chunk))


def run_once(cfg: Config, ask=backends.ask, imap_factory=None, today=None) -> Result:
    state = State(cfg.state_file)
    if cfg.dry_run:
        state.save = lambda: None
    result = Result()
    for acct in cfg.accounts:
        try:
            sort_account(cfg, acct, state, result, ask=ask, imap_factory=imap_factory, today=today)
        except Pause as err:
            log.warning("pausing until next check: %s", err)
            result.problems[SORTING] = f"Can't sort mail: {err}"
            break
        except Exception as err:
            reason = str(err).removeprefix(f"{acct.name}: ")
            log.error("%s: %s", acct.name, reason)
            result.problems[acct.name] = f"{acct.name}: {reason}"
    log.info("checked %d new emails, %s %d", result.checked,
             "would star" if cfg.dry_run else "starred", len(result.starred))
    return result
