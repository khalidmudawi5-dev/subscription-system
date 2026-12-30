"""طلبات HTTP آمنة: منع العناوين الداخلية، حد للحجم، إعادة محاولة، واحترام robots.txt."""
from __future__ import annotations

import ipaddress
import os
import re
import socket
import time
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from . import rules
from .text import html_to_text, safe_url, url_key

AGENT = "JobPortalPersonal/1.0 (personal job tracker; low volume)"
MAX_BYTES = 3_000_000
# مواقع تمنع شروطها القراءة الآلية: لا نفتحها من البرنامج إطلاقًا، والتأكيد يدوي.
MANUAL_HOSTS = ("linkedin.com", "indeed.com", "bayt.com", "gulftalent.com", "tanqeeb.com", "naukrigulf.com",
                "glassdoor.com", "wuzzuf.net", "jadarat.sa", "monstergulf.com", "foundit.in", "foundit.sa")
_SECRETS = ("RAPIDAPI_KEY", "JOOBLE_API_KEY", "TELEGRAM_BOT_TOKEN", "SMTP_PASSWORD", "IMAP_PASSWORD",
            "TRANSLATE_API_KEY", "PORTAL_SECRET_KEY", "PORTAL_PASSWORD_HASH")


class NetError(Exception):
    pass


class Blocked(NetError):
    """الموقع غير مسموح قراءته آليًا."""


def scrub(message) -> str:
    """يزيل أي سر من نص الخطأ قبل تسجيله."""
    text = str(message)
    for name in _SECRETS:
        value = os.environ.get(name, "")
        if len(value) >= 6:
            text = text.replace(value, "***")
    return text[:500]


def is_manual(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in MANUAL_HOSTS) or bool(re.search(r"(^|\.)indeed\.[a-z.]+$", host))


def _check_public(url: str) -> None:
    host = urlsplit(url).hostname or ""
    if os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy"):
        # خلف proxy خارجي تتم ترجمة الاسم هناك؛ نمنع العناوين الصريحة والأسماء المحلية فقط.
        try:
            addresses = [ipaddress.ip_address(host)]
        except ValueError:
            if "." not in host or host.endswith((".local", ".internal", ".localhost")):
                raise NetError("عنوان داخلي غير مسموح") from None
            return
    else:
        try:
            addresses = [ipaddress.ip_address(i[4][0].split("%")[0]) for i in socket.getaddrinfo(host, None)]
        except (OSError, UnicodeError) as exc:
            raise NetError("تعذر الوصول لاسم الموقع") from exc
    if not addresses or any(not a.is_global for a in addresses):
        raise NetError("عنوان داخلي غير مسموح")


def _client(timeout: float = 20) -> httpx.Client:
    return httpx.Client(timeout=timeout, follow_redirects=False, headers={"User-Agent": AGENT, "Accept-Language": "ar,en;q=0.8"})


def fetch_page(url: str, *, robots: bool = True) -> tuple[int, str, str]:
    """(status, الرابط النهائي, HTML) مع فحص كل تحويل."""
    url = safe_url(url)
    if not url:
        raise NetError("رابط غير صالح")
    with _client() as client:
        for _ in range(6):
            if is_manual(url):
                raise Blocked("الموقع لا يسمح بالفحص الآلي")
            _check_public(url)
            if robots and not _allowed(client, url):
                raise Blocked("robots.txt لا يسمح بفحص الصفحة")
            with client.stream("GET", url) as resp:
                if resp.is_redirect and resp.headers.get("location"):
                    url = safe_url(urljoin(url, resp.headers["location"]))
                    if not url:
                        raise NetError("تحويل لرابط غير صالح")
                    continue
                body = b""
                for chunk in resp.iter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        break
                return resp.status_code, url, body[:MAX_BYTES].decode(resp.encoding or "utf-8", "replace")
    raise NetError("تحويلات كثيرة")


_robots: dict[str, tuple[float, RobotFileParser | None]] = {}


def _allowed(client: httpx.Client, url: str) -> bool:
    parts = urlsplit(url)
    base = f"{parts.scheme}://{parts.netloc}"
    cached = _robots.get(base)
    if not cached or time.time() - cached[0] > 86400:
        parser = None
        try:
            resp = client.get(base + "/robots.txt")
            if resp.status_code == 200 and len(resp.content) < 500_000:
                parser = RobotFileParser()
                parser.parse(resp.text.splitlines())
        except httpx.HTTPError:
            pass
        _robots[base] = cached = (time.time(), parser)
    return cached[1] is None or cached[1].can_fetch(AGENT, url)


def api(method: str, url: str, *, tries: int = 3, sleep=time.sleep, **kwargs):
    """نداء API رسمي مع إعادة محاولة متدرجة. يرجع JSON."""
    last = ""
    for attempt in range(tries):
        wait = 2 ** (attempt + 1)
        try:
            with _client(30) as client:
                resp = client.request(method, url, **kwargs)
            if resp.status_code < 300:
                return resp.json()
            last = f"HTTP {resp.status_code}"
            if resp.status_code == 429:
                retry_after = resp.headers.get("retry-after", "")
                wait = min(int(retry_after) if retry_after.isdigit() else wait * 3, 60)
            elif resp.status_code < 500:
                raise NetError(last)      # خطأ مفتاح أو عنوان: الإعادة لن تفيد
        except httpx.HTTPError as exc:
            last = f"{type(exc).__name__}: {exc}"
        except ValueError as exc:
            raise NetError("رد غير مفهوم من المصدر") from exc
        if attempt < tries - 1:
            sleep(wait)
    raise NetError(scrub(last))


def verify_link(url: str) -> tuple[str, str]:
    """(الحالة، ملاحظة): ok | closed | manual | broken."""
    url = safe_url(url)
    if not url:
        return "broken", "لا يوجد رابط صالح"
    try:
        status, final, page = fetch_page(url)
    except Blocked as exc:
        return "manual", f"{exc}. افتح الرابط وأكّده بنفسك"
    except (NetError, httpx.HTTPError, httpx.InvalidURL) as exc:
        return "broken", scrub(exc) or type(exc).__name__
    if status in (404, 410):
        return "closed", f"الصفحة غير موجودة (HTTP {status})"
    if status in (401, 403, 405, 429, 451, 999):
        return "manual", f"الموقع رفض الفحص الآلي (HTTP {status}). افتح الرابط وأكّده بنفسك"
    if status >= 400:
        return "broken", f"HTTP {status}"
    if url_key(url) and not url_key(final):
        return "closed", "الرابط يحوّل إلى صفحة عامة، والإعلان أُزيل"
    from .sources import jsonld
    from .db import now
    for item in jsonld.postings(page, final):
        if item.get("valid_through") and item["valid_through"] < now():
            return "closed", "انتهى تاريخ التقديم في الإعلان"
    if rules.looks_closed(html_to_text(page)[:20000]):
        return "closed", "الصفحة تذكر أن التقديم مغلق"
    return "ok", "الرابط يعمل"
