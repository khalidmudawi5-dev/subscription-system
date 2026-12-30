"""قراءة بيانات JobPosting (schema.org) التي تنشرها مواقع الشركات خصيصًا للقراءة الآلية."""
from __future__ import annotations

import json
import time
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .. import rules
from ..db import parse_iso
from ..text import html_to_text, safe_url, url_key


def _walk(node):
    if isinstance(node, list):
        for x in node:
            yield from _walk(x)
    elif isinstance(node, dict):
        kind = node.get("@type")
        if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
            yield node
        else:
            for x in node.values():
                if isinstance(x, (dict, list)):
                    yield from _walk(x)


def _name(value) -> str:
    if isinstance(value, list):
        value = value[0] if value else ""
    return str(value.get("name") or "") if isinstance(value, dict) else str(value or "")


def _place(value) -> str:
    out = []
    for loc in value if isinstance(value, list) else [value]:
        address = loc.get("address") if isinstance(loc, dict) else loc
        if isinstance(address, dict):
            out += [_name(address.get(k)) for k in ("addressLocality", "addressRegion", "addressCountry")]
        elif address:
            out.append(str(address))
    return ", ".join(x for x in out if x)


def postings(page: str, base: str) -> list[dict]:
    out = []
    for tag in BeautifulSoup(page, "html.parser").find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "", strict=False)
        except ValueError:
            continue
        for j in _walk(data):
            url = safe_url(urljoin(base, str(j.get("url") or "")))
            url = url if url_key(url) else base
            out.append({"title": html_to_text(str(j.get("title") or "")), "company": _name(j.get("hiringOrganization")),
                        "location": _place(j.get("jobLocation")), "url": url, "apply_url": "",
                        "posted": parse_iso(str(j.get("datePosted") or "")), "basis": "source",
                        "valid_through": parse_iso(str(j.get("validThrough") or "")),
                        "description": html_to_text(str(j.get("description") or "")), "ref": "", "complete": True, "listed": False})
    return out


def crawl(url: str, limit: int = 15) -> list[dict]:
    from ..net import Blocked, NetError, fetch_page
    status, final, page = fetch_page(url)
    if status != 200:
        raise NetError(f"HTTP {status}")
    found = postings(page, final)
    if found:
        return found
    host, links = urlsplit(final).hostname, []
    for a in BeautifulSoup(page, "html.parser").find_all("a", href=True):
        link = safe_url(urljoin(final, a["href"]))
        if link and urlsplit(link).hostname == host and link not in links and rules.match_role(a.get_text(" ", strip=True)):
            links.append(link)
    for link in links[:limit]:
        time.sleep(1)
        try:
            status, final, page = fetch_page(link)
        except (Blocked, NetError):
            continue
        if status == 200:
            found += postings(page, final)
    return found
