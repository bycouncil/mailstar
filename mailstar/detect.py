"""Find the IMAP server for an email address from its domain."""

from __future__ import annotations

import functools
import json
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

BUILT_IN = {"purelymail.com": "imap.purelymail.com"}
PROVIDER_LIST = "https://autoconfig.thunderbird.net/v1.1/"
DNS = "https://dns.google/resolve?type=MX&name="


class DetectError(Exception):
    pass


def _get(url: str) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": "mailstar"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.read()
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return None
        raise


def _provider_host(domain: str) -> str | None:
    if domain in BUILT_IN:
        return BUILT_IN[domain]
    xml = _get(PROVIDER_LIST + domain)
    if xml is None:
        return None
    servers = [s for s in ET.fromstring(xml).iter("incomingServer")
               if s.get("type") == "imap" and s.findtext("socketType") == "SSL" and s.findtext("port") == "993"]
    for server in servers:
        if "password-cleartext" in [a.text for a in server.findall("authentication")]:
            return server.findtext("hostname")
    if servers:
        raise DetectError(f"{servers[0].findtext('hostname')} doesn't allow password sign-in, so mailstar can't use it")
    return None


def _mail_provider(domain: str) -> str | None:
    """The domain that receives this domain's mail, such as google.com."""
    answers = json.loads(_get(DNS + domain) or b"{}").get("Answer", [])
    records = sorted((int(pref), host) for pref, host in
                     (a["data"].split() for a in answers if a.get("type") == 15))
    if not records:
        return None
    return ".".join(records[0][1].lower().rstrip(".").split(".")[-2:])


@functools.lru_cache
def imap_host(email: str) -> str:
    domain = email.rpartition("@")[2].strip().lower() if "@" in email else ""
    try:
        domain = domain.encode("idna").decode()
    except UnicodeError:
        domain = ""
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", domain):
        raise DetectError(f"can't tell the IMAP server from {email!r}; fill it in")
    try:
        host = _provider_host(domain)
        if not host:
            provider = _mail_provider(domain)
            host = _provider_host(provider) if provider and provider != domain else None
    except (OSError, ValueError, ET.ParseError) as err:
        raise DetectError(f"couldn't look up the IMAP server for {domain}: {err}") from err
    if not host:
        raise DetectError(f"no known IMAP server for {domain}; fill it in")
    return host
