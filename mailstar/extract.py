"""Turn a raw (possibly truncated) message into the short summary Claude sees."""

from __future__ import annotations

import email
import email.policy
import email.utils
import re
from dataclasses import dataclass
from html.parser import HTMLParser


@dataclass
class Summary:
    sender: str
    to: str
    cc: str
    subject: str
    date: str
    mailing_list: bool
    automated: bool
    body: str
    address: str = ""
    message_id: str = ""
    in_reply_to: str = ""

    def as_dict(self, ref: str) -> dict:
        data = {
            "id": ref,
            "from": self.sender,
            "to": self.to,
            "subject": self.subject,
            "date": self.date,
            "body": self.body,
        }
        if self.cc:
            data["cc"] = self.cc
        if self.mailing_list:
            data["mailing_list"] = True
        if self.automated:
            data["automated"] = True
        return data


class _TextOnly(HTMLParser):
    _skip = {"script", "style", "head", "title"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._skip:
            self._depth += 1
        elif tag in ("br", "p", "div", "tr", "li", "h1", "h2", "h3"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self._skip and self._depth:
            self._depth -= 1

    def handle_data(self, data):
        if not self._depth:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _TextOnly()
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # truncated or broken HTML: keep what we got
        pass
    return "".join(parser.parts)


def _clean(text: str, limit: int) -> str:
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(">"):
            continue
        if re.match(r"^On .{5,200} wrote:$", stripped):
            break
        lines.append(stripped)
    text = re.sub(r"[ \t\u00a0\u200b\u200c\u034f]+", " ", "\n".join(lines))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > limit:
        text = text[:limit].rstrip() + " …"
    return text


def _header(msg, name: str) -> str:
    try:
        value = msg.get(name)
        return re.sub(r"\s+", " ", str(value)).strip() if value is not None else ""
    except Exception:
        return ""


def _body(msg) -> str:
    plain, html = None, None
    try:
        parts = msg.walk()
        for part in parts:
            if part.is_multipart() or part.get_content_disposition() == "attachment":
                continue
            ctype = part.get_content_type()
            if ctype not in ("text/plain", "text/html"):
                continue
            try:
                content = part.get_content()
            except Exception:
                payload = part.get_payload(decode=True) or b""
                content = payload.decode("utf-8", "replace")
            if ctype == "text/plain" and plain is None and content.strip():
                plain = content
            elif ctype == "text/html" and html is None:
                html = content
    except Exception:
        pass
    if plain is not None:
        return plain
    if html is not None:
        return html_to_text(html)
    return ""


def message_ids(value: str) -> list[str]:
    """Message ids that are safe to put in an IMAP search."""
    return re.findall(r"<[!#-;=?-\[\]-~]{3,250}>", value)


def summarize(raw: bytes, body_chars: int = 1500) -> Summary:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    auto = _header(msg, "Auto-Submitted").lower()
    precedence = _header(msg, "Precedence").lower()
    return Summary(
        sender=_header(msg, "From"),
        to=_header(msg, "To")[:300],
        cc=_header(msg, "Cc")[:300],
        subject=_header(msg, "Subject")[:300],
        date=_header(msg, "Date"),
        mailing_list=bool(_header(msg, "List-Id") or _header(msg, "List-Unsubscribe")),
        automated=(auto not in ("", "no")) or precedence in ("bulk", "list", "junk"),
        body=_clean(_body(msg), body_chars),
        address=email.utils.parseaddr(_header(msg, "From"))[1],
        message_id=next(iter(message_ids(_header(msg, "Message-ID"))), ""),
        in_reply_to=next(iter(message_ids(_header(msg, "In-Reply-To"))), ""),
    )
