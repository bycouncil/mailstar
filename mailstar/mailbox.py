"""The small slice of IMAP this tool uses: list new UIDs, peek, add a star.

It never deletes, moves, expunges, sends or removes flags. The only write is
`UID STORE +FLAGS.SILENT (\\Flagged)`, which Gmail shows as a star.
"""

from __future__ import annotations

import datetime as dt
import imaplib
import re
import ssl
from dataclasses import dataclass

from .config import Account
from .detect import DetectError, imap_host

STAR = r"\Flagged"


class MailboxError(Exception):
    pass


@dataclass
class Fetched:
    uid: int
    flags: set[str]
    raw: bytes


def quote(name: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_./-]+", name):
        return name
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _check(typ, data, what: str):
    if typ != "OK":
        detail = b" ".join(d for d in data if isinstance(d, bytes)).decode("utf-8", "replace")
        raise MailboxError(f"{what} failed: {typ} {detail}".strip())
    return data


def parse_fetch(data) -> list[Fetched]:
    """Parse imaplib's FETCH reply into (uid, flags, raw bytes)."""
    out = []
    items = list(data or [])
    for i, item in enumerate(items):
        if not isinstance(item, tuple):
            continue
        meta = item[0]
        nxt = items[i + 1] if i + 1 < len(items) else None
        if isinstance(nxt, bytes):  # some servers put FLAGS after the literal
            meta = meta + b" " + nxt
        meta_s = meta.decode("utf-8", "replace")
        uid_m = re.search(r"\bUID (\d+)", meta_s)
        if not uid_m:
            continue
        flags_m = re.search(r"\bFLAGS \(([^)]*)\)", meta_s)
        flags = set(flags_m.group(1).split()) if flags_m else set()
        out.append(Fetched(int(uid_m.group(1)), flags, item[1] or b""))
    return out


def run(command, *args, what: str):
    """Run one IMAP command and turn any failure into MailboxError."""
    try:
        return _check(*command(*args), what)
    except (OSError, imaplib.IMAP4.error) as err:
        raise MailboxError(f"{what}: {err}") from err


def day(date: dt.date) -> str:
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    return f"{date.day}-{months[date.month - 1]}-{date.year}"


def connect(account: Account, timeout: float = 60, imap_factory=None):
    """Sign in; returns the connection and the server's name."""
    host = account.host
    try:
        if imap_factory:
            conn = imap_factory(account)
        else:
            host = host or imap_host(account.username)
            conn = imaplib.IMAP4_SSL(host, account.port, ssl_context=ssl.create_default_context(), timeout=timeout)
        _check(*conn.login(account.username, account.password()), "login")
    except (OSError, imaplib.IMAP4.error, DetectError) as err:
        raise MailboxError(f"{account.name}: {err}") from err
    return conn, host


class Mailbox:
    def __init__(self, account: Account, timeout: float = 60, imap_factory=None):
        self.account = account
        self.timeout = timeout
        self.imap_factory = imap_factory
        self.conn = None
        self.uidvalidity = 0
        self.host = account.host

    def __enter__(self):
        self.conn, self.host = connect(self.account, self.timeout, self.imap_factory)
        try:
            _check(*self.conn.select(quote(self.account.mailbox)), f"select {self.account.mailbox}")
            _, vals = self.conn.response("UIDVALIDITY")
            vals = [v for v in (vals or []) if v]
            if not vals:
                raise MailboxError("server sent no UIDVALIDITY")
            self.uidvalidity = int(vals[-1])
        except (OSError, imaplib.IMAP4.error) as err:
            raise MailboxError(f"{self.account.name}: {err}") from err
        return self

    def __exit__(self, *exc):
        if self.conn is not None:
            try:
                self.conn.logout()
            except Exception:
                pass

    def _search(self, criteria: str) -> list[int]:
        try:
            data = _check(*self.conn.uid("SEARCH", None, criteria), "search")
        except imaplib.IMAP4.error as err:
            raise MailboxError(f"{self.account.name}: search: {err}") from err
        uids = []
        for chunk in data:
            if chunk:
                uids.extend(int(x) for x in chunk.split())
        return sorted(set(uids))

    def uids_after(self, last_uid: int) -> list[int]:
        # "n:*" always matches the newest message, even below n, so filter.
        return [u for u in self._search(f"UID {last_uid + 1}:*") if u > last_uid]

    def uids_since(self, date: dt.date) -> list[int]:
        return self._search(f"SINCE {day(date)}")

    def newest_uid(self) -> int:
        uids = self._search("ALL")
        return uids[-1] if uids else 0

    def fetch(self, uids: list[int], fetch_bytes: int) -> list[Fetched]:
        if not uids:
            return []
        uidset = ",".join(str(u) for u in uids)
        try:
            data = _check(
                *self.conn.uid("FETCH", uidset, f"(UID FLAGS BODY.PEEK[]<0.{int(fetch_bytes)}>)"),
                "fetch",
            )
        except imaplib.IMAP4.error as err:
            raise MailboxError(f"{self.account.name}: fetch: {err}") from err
        return sorted(parse_fetch(data), key=lambda f: f.uid)

    def star(self, uids: list[int]) -> None:
        if not uids:
            return
        uidset = ",".join(str(u) for u in uids)
        try:
            _check(*self.conn.uid("STORE", uidset, "+FLAGS.SILENT", f"({STAR})"), "store")
        except imaplib.IMAP4.error as err:
            raise MailboxError(f"{self.account.name}: store: {err}") from err
