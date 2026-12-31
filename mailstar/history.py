"""Facts from the person's own mailbox: who they write to, what they read and what they star.

Every folder is opened read-only, on a connection of its own.
"""

from __future__ import annotations

import datetime as dt
import re
import time

from .config import Account
from .extract import Summary, message_ids, summarize
from .mailbox import connect, day, quote, run

READ_DAYS = 90
WROTE_DAYS = 365
MAX_PER_SENDER = 50
MAX_STARS = 60
MAX_EXAMPLES = 15
BUDGET_SECONDS = 90

ADDRESS = re.compile(r"[A-Za-z0-9._%+=-]{1,100}@[A-Za-z0-9.-]{1,100}")
SENT_NAMES = ("sent", "sent items", "sent messages", "sent mail", "inbox.sent")


def parse_folders(data) -> list[tuple[set[str], str]]:
    folders = []
    for line in data or []:
        if not isinstance(line, bytes):
            continue
        m = re.match(r'\(([^)]*)\) (?:"(?:[^"\\]|\\.)*"|NIL) (.+)$', line.decode("ascii", "replace"))
        if m:
            name = m.group(2).strip()
            if name.startswith('"'):
                name = re.sub(r"\\(.)", r"\1", name[1:-1])
            folders.append((set(m.group(1).lower().split()), name))
    return folders


def parse_labels(text: str) -> set[str]:
    m = re.search(r'X-GM-LABELS \(((?:"(?:[^"\\]|\\.)*"|[^")])*)\)', text)
    return {(a or b).lstrip("\\") for a, b in re.findall(r'"((?:[^"\\]|\\.)*)"|([^\s"]+)', m.group(1))} if m else set()


class History:
    def __init__(self, account: Account, imap_factory=None, today: dt.date | None = None, clock=time.monotonic):
        self.account = account
        self.imap_factory = imap_factory
        self.today = today or dt.date.today()
        self.clock = clock
        self.deadline = clock() + BUDGET_SECONDS
        self.wrote: dict[str, int] = {}
        self.read: dict[str, dict] = {}

    def __enter__(self):
        self.conn, _ = connect(self.account, imap_factory=self.imap_factory)
        try:
            folders = parse_folders(run(self.conn.list, what="list"))
        except Exception:
            self.__exit__()
            raise
        special = {flag: name for flags, name in folders for flag in flags if flag in ("\\sent", "\\all")}
        by_name = {name.lower(): name for _, name in folders}
        self.sent = special.get("\\sent") or next((by_name[n] for n in SENT_NAMES if n in by_name), None)
        self.mail = special.get("\\all") or self.account.mailbox
        self.gmail = "X-GM-EXT-1" in (getattr(self.conn, "capabilities", None) or ())
        return self

    def __exit__(self, *exc):
        try:
            self.conn.logout()
        except Exception:
            pass

    def describe(self) -> str:
        return f"sent mail in {self.sent or 'no folder found'}, other mail in {self.mail}"

    def _open(self, folder: str) -> None:
        run(self.conn.select, quote(folder), True, what=f"open {folder}")

    def _search(self, criteria: str) -> list[int]:
        data = run(self.conn.uid, "SEARCH", None, criteria, what="search")
        return sorted({int(x) for chunk in data if chunk for x in chunk.split()})

    def _fetch(self, uids: list[int], what: str) -> list:
        return run(self.conn.uid, "FETCH", ",".join(map(str, uids)), what, what="fetch") if uids else []

    def _time_left(self) -> bool:
        return self.clock() < self.deadline

    def facts(self, mail: dict[int, Summary]) -> dict[int, dict]:
        """What the mailbox says about each new email's sender and thread, by UID."""
        me = self.account.username.lower()
        senders = {uid: s.address.lower() for uid, s in mail.items()
                   if ADDRESS.fullmatch(s.address) and s.address.lower() != me}
        out: dict[int, dict] = {uid: {} for uid in mail}

        if self.sent:
            self._open(self.sent)
            for address in sorted(set(senders.values()) - set(self.wrote)):
                if not self._time_left():
                    break
                since = day(self.today - dt.timedelta(days=WROTE_DAYS))
                self.wrote[address] = len(self._search(f'TO "{address}" SINCE {since}'))
            for uid, summary in mail.items():
                if summary.in_reply_to and self._time_left():
                    if self._search(f'HEADER Message-ID "{summary.in_reply_to}"'):
                        out[uid]["answers_your_email"] = True

        self._open(self.mail)
        for address in sorted(set(senders.values()) - set(self.read)):
            if not self._time_left():
                break
            since = day(self.today - dt.timedelta(days=READ_DAYS))
            uids = self._search(f'FROM "{address}" SINCE {since} BEFORE {day(self.today)}')[-MAX_PER_SENDER:]
            flags = [str(line) for line in self._fetch(uids, "(UID FLAGS)")]
            self.read[address] = {"earlier_emails": len(uids), "you_read": sum("\\Seen" in f for f in flags),
                                  "you_answered": sum("\\Answered" in f for f in flags)}
        for uid, address in senders.items():
            if address in self.wrote:
                out[uid]["you_wrote_to_them"] = self.wrote[address]
            out[uid].update(self.read.get(address, {}))

        if self.gmail:
            self._open(self.account.mailbox)
            for line in self._fetch(sorted(mail), "(UID X-GM-LABELS)"):
                text = line.decode("utf-8", "replace") if isinstance(line, bytes) else ""
                m = re.search(r"\bUID (\d+)", text)
                if m and int(m.group(1)) in out:
                    out[int(m.group(1))]["gmail_important"] = "Important" in parse_labels(text)
        return out

    def starred(self) -> list[dict]:
        """The latest emails that have a star now."""
        self._open(self.mail)
        uids = self._search(f"FLAGGED SINCE {day(self.today - dt.timedelta(days=READ_DAYS))}")[-MAX_STARS:]
        found = []
        for item in self._fetch(uids, "(UID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID)])"):
            if isinstance(item, tuple):
                star = star_record(summarize(item[1]))
                if star:
                    found.append(star)
        return found

    def examples(self, added_by_mailstar: list[dict], ignore: set[str], starred: list[dict]) -> dict:
        """Stars the person added themselves, and mailstar's stars that they took off."""
        now = {s["id"] for s in starred}
        ours = {s["id"] for s in added_by_mailstar}
        added = [s for s in starred if s["id"] not in ours and s["id"] not in ignore]
        removed = []
        self._open(self.mail)
        for star in reversed(added_by_mailstar):
            if len(removed) == MAX_EXAMPLES or not self._time_left():
                break
            if star["id"] not in now and message_ids(star["id"]) and self._search(f'HEADER Message-ID "{star["id"]}" UNFLAGGED'):
                removed.append(star)

        def show(stars):
            return [{"from": s["from"], "subject": s["subject"]} for s in stars]

        return {key: value for key, value in (("starred_by_hand", show(added[-MAX_EXAMPLES:])),
                                              ("star_removed", show(removed))) if value}


def star_record(summary: Summary) -> dict | None:
    if not summary.message_id:
        return None
    return {"id": summary.message_id, "from": summary.sender[:200], "subject": summary.subject[:200]}

